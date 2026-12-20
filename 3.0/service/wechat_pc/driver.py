"""本机微信 4.x 客户端接入（P1 骨架）。

与 `wechat/`（网页版桥接）并列的新传输方式：读取走本地数据库解密，发送走
UIA + 坐标/OCR 混合，不做 DLL 注入。真实能力由第三方 `wechatauto-replica`
提供，在方法内延迟导入；未安装时返回稳定错误码，不影响默认 `bridge` 模式。
"""

from __future__ import annotations

import asyncio
import importlib
from dataclasses import dataclass
from typing import Any, Protocol


class PcDriverError(RuntimeError):
    """驱动不可用；`str(exc)` 是稳定错误码，可直接写审计。"""


@dataclass(frozen=True, slots=True)
class PcProbe:
    ok: bool
    logged_in: bool
    ready: bool
    error: str | None = None


@dataclass(frozen=True, slots=True)
class PcSendOutcome:
    ok: bool
    verified: bool = False
    error: str | None = None


@dataclass(frozen=True, slots=True)
class PcImageSave:
    ok: bool
    path: str | None = None
    error: str | None = None


class PcDriver(Protocol):
    async def probe(self) -> PcProbe: ...

    async def send_text(self, *, who: str, text: str) -> PcSendOutcome: ...

    async def send_image(self, *, who: str, path: str) -> PcSendOutcome: ...

    async def save_image(self, *, who: str, local_id: int, save_dir: str) -> PcImageSave: ...

    async def aclose(self) -> None: ...


def _looks_ok(result: object) -> bool:
    if isinstance(result, bool):
        return result
    if result is None:
        return False
    return bool(getattr(result, "is_success", False))


class WechatautoDriver:
    """基于 `wechatauto-replica` 的真实驱动（Windows、微信 4.x、需已登录）。"""

    def __init__(self, *, verify: bool = True) -> None:
        self._verify = verify
        self._db: Any = None

    async def probe(self) -> PcProbe:
        try:
            info = await asyncio.to_thread(self._self_info)
        except PcDriverError as exc:
            return PcProbe(ok=False, logged_in=False, ready=False, error=str(exc))
        except Exception:
            return PcProbe(ok=False, logged_in=False, ready=False, error="pc_probe_failed")
        username = info.get("username") if isinstance(info, dict) else None
        logged_in = bool(username)
        return PcProbe(ok=logged_in, logged_in=logged_in, ready=logged_in)

    async def send_text(self, *, who: str, text: str) -> PcSendOutcome:
        try:
            result = await asyncio.to_thread(self._quick_send, who, text)
        except PcDriverError as exc:
            return PcSendOutcome(ok=False, error=str(exc))
        except Exception:
            return PcSendOutcome(ok=False, error="pc_send_failed")
        ok = _looks_ok(result)
        return PcSendOutcome(
            ok=ok,
            verified=ok and self._verify,
            error=None if ok else "pc_send_unconfirmed",
        )

    async def send_image(self, *, who: str, path: str) -> PcSendOutcome:
        try:
            result = await asyncio.to_thread(self._quick_send_image, who, path)
        except PcDriverError as exc:
            return PcSendOutcome(ok=False, error=str(exc))
        except Exception:
            return PcSendOutcome(ok=False, error="pc_send_failed")
        ok = _looks_ok(result)
        return PcSendOutcome(
            ok=ok,
            verified=ok and self._verify,
            error=None if ok else "pc_send_unconfirmed",
        )

    async def save_image(self, *, who: str, local_id: int, save_dir: str) -> PcImageSave:
        try:
            saved = await asyncio.to_thread(self._download_image, who, local_id, save_dir)
        except PcDriverError as exc:
            return PcImageSave(ok=False, error=str(exc))
        except Exception:
            return PcImageSave(ok=False, error="pc_image_failed")
        if not saved:
            return PcImageSave(ok=False, error="pc_image_not_found")
        return PcImageSave(ok=True, path=str(saved))

    async def aclose(self) -> None:
        self._db = None

    def _self_info(self) -> Any:
        return self._connect().get_self_info()

    def _connect(self) -> Any:
        if self._db is not None:
            return self._db
        try:
            module = importlib.import_module("wechatauto")
        except ImportError as exc:
            raise PcDriverError("pc_driver_missing") from exc
        try:
            self._db = module.WeChatDB()
        except Exception as exc:
            raise PcDriverError("pc_client_unavailable") from exc
        return self._db

    def _quick_send(self, who: str, text: str) -> Any:
        try:
            guia = importlib.import_module("wechatauto.guia")
        except ImportError as exc:
            raise PcDriverError("pc_driver_missing") from exc
        return guia.quick_send(text, who, verify=self._verify)

    def _quick_send_image(self, who: str, path: str) -> Any:
        try:
            guia = importlib.import_module("wechatauto.guia")
        except ImportError as exc:
            raise PcDriverError("pc_driver_missing") from exc
        return guia.quick_send_image(path, who, verify=self._verify)

    def _download_image(self, who: str, local_id: int, save_dir: str) -> Any:
        try:
            media = importlib.import_module("wechatauto.media")
        except ImportError as exc:
            raise PcDriverError("pc_driver_missing") from exc
        downloader = media.MediaDownloader(self._connect(), save_dir=save_dir)
        return downloader.download_image(who, local_id, tier="best")
