"""个人微信桥接 HTTP 客户端。

个人微信登录、群/联系人查找和消息发送由独立 Node 桥接进程负责；后端只通过
本机 HTTP 桥接协议调用它，不在 FastAPI 进程中保存微信登录态或二维码。
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Protocol

import httpx

from wechat.targets import WechatTarget


@dataclass(frozen=True, slots=True)
class WechatSendResult:
    ok: bool
    attempts: int
    request_id: str
    error: str | None = None
    deduplicated: bool = False


@dataclass(frozen=True, slots=True)
class WechatBridgeStatus:
    ok: bool
    logged_in: bool
    ready: bool
    error: str | None = None


@dataclass(frozen=True, slots=True)
class WechatLogoutResult:
    ok: bool
    error: str | None = None


class WechatBridge(Protocol):
    async def send(
        self,
        target: WechatTarget,
        text: str,
        *,
        request_id: str | None = None,
    ) -> WechatSendResult: ...

    async def status(self) -> WechatBridgeStatus: ...

    async def logout(self) -> WechatLogoutResult: ...

    async def aclose(self) -> None: ...


def _safe_error(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    cleaned = value.strip()[:80]
    if not cleaned or not all(ch.isalnum() or ch in "_.:-" for ch in cleaned):
        return None
    return cleaned


class WechatBridgeClient:
    def __init__(
        self,
        *,
        base_url: str,
        token: str = "",
        timeout: float = 10.0,
        max_attempts: int = 3,
        http: httpx.AsyncClient | None = None,
        retry_delay: float = 0.1,
        allowed_targets: Iterable[WechatTarget] | None = None,
    ) -> None:
        url = base_url.strip().rstrip("/")
        if not url.startswith(("http://", "https://")):
            raise ValueError("WECHAT_BRIDGE_URL 必须以 http:// 或 https:// 开头")
        self._base_url = url
        self._token = token.strip()
        self._attempts = min(max(max_attempts, 1), 3)
        self._timeout = max(timeout, 0.1)
        self._retry_delay = max(retry_delay, 0.0)
        self._http = http or httpx.AsyncClient(timeout=self._timeout)
        self._owns_http = http is None
        self._allowed_targets = (
            frozenset(allowed_targets) if allowed_targets is not None else None
        )

    async def aclose(self) -> None:
        if self._owns_http:
            await self._http.aclose()

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._token}"} if self._token else {}

    async def send(
        self,
        target: WechatTarget,
        text: str,
        *,
        request_id: str | None = None,
    ) -> WechatSendResult:
        request_key = request_id or uuid.uuid4().hex
        if self._allowed_targets is not None and target not in self._allowed_targets:
            # 白名单是发送前的硬闸门：即使内部调用方传错目标，也不会发出 HTTP 请求。
            return WechatSendResult(
                ok=False,
                attempts=0,
                request_id=request_key,
                error="target_not_allowed",
            )
        payload = {
            "target_kind": target.kind.value,
            "target": target.target,
            "text": text,
            "request_id": request_key,
        }
        last_error = "bridge_error"
        attempts = 0
        for attempt in range(1, self._attempts + 1):
            attempts = attempt
            try:
                response = await self._http.post(
                    f"{self._base_url}/send", json=payload, headers=self._headers()
                )
            except Exception as exc:
                last_error = type(exc).__name__
            else:
                if response.status_code == 200:
                    try:
                        body = response.json()
                    except ValueError:
                        last_error = "invalid_response"
                    else:
                        if isinstance(body, dict) and body.get("ok") is True:
                            return WechatSendResult(
                                ok=True,
                                attempts=attempts,
                                request_id=request_key,
                                deduplicated=bool(body.get("deduplicated", False)),
                            )
                        last_error = _safe_error(
                            body.get("error") if isinstance(body, dict) else None
                        ) or "bridge_rejected"
                        return WechatSendResult(
                            ok=False,
                            attempts=attempts,
                            request_id=request_key,
                            error=last_error,
                        )
                else:
                    last_error = f"http_{response.status_code}"
                    if response.status_code in {400, 401, 403, 404, 409, 413, 422}:
                        return WechatSendResult(
                            ok=False,
                            attempts=attempts,
                            request_id=request_key,
                            error=last_error,
                        )
            if attempt < self._attempts and self._retry_delay:
                await asyncio.sleep(self._retry_delay * attempt)
        return WechatSendResult(
            ok=False,
            attempts=attempts,
            request_id=request_key,
            error=last_error,
        )

    async def status(self) -> WechatBridgeStatus:
        try:
            response = await self._http.get(
                f"{self._base_url}/status", headers=self._headers()
            )
        except Exception as exc:
            return WechatBridgeStatus(
                ok=False, logged_in=False, ready=False, error=type(exc).__name__
            )
        if response.status_code != 200:
            return WechatBridgeStatus(
                ok=False,
                logged_in=False,
                ready=False,
                error=f"http_{response.status_code}",
            )
        try:
            body = response.json()
        except ValueError:
            return WechatBridgeStatus(
                ok=False, logged_in=False, ready=False, error="invalid_response"
            )
        if not isinstance(body, dict):
            return WechatBridgeStatus(
                ok=False, logged_in=False, ready=False, error="invalid_response"
            )
        return WechatBridgeStatus(
            ok=bool(body.get("ok", True)),
            logged_in=bool(body.get("logged_in", False)),
            ready=bool(body.get("ready", False)),
            error=_safe_error(body.get("error")),
        )

    async def logout(self) -> WechatLogoutResult:
        try:
            response = await self._http.post(
                f"{self._base_url}/logout", headers=self._headers()
            )
        except Exception as exc:
            return WechatLogoutResult(ok=False, error=type(exc).__name__)
        if response.status_code != 200:
            return WechatLogoutResult(ok=False, error=f"http_{response.status_code}")
        try:
            body = response.json()
        except ValueError:
            return WechatLogoutResult(ok=False, error="invalid_response")
        if isinstance(body, dict) and body.get("ok") is True:
            return WechatLogoutResult(ok=True)
        error = body.get("error") if isinstance(body, dict) else None
        return WechatLogoutResult(ok=False, error=_safe_error(error) or "bridge_rejected")
