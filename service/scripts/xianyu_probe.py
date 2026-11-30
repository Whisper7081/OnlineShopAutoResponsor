#!/usr/bin/env python
"""闲鱼真实推送探测（一次性 spike 脚本，用户在自己账号上运行）。

目的：用真实推送校准我们目前「猜」的字段路径。现有实现（pyxianyu
``XianyuLive.handle_message``）假设：

    payload["1"]["2"]                          -> cid（会话 id）
    payload["1"]["10"]["senderUserId"]         -> 发送者 id
    payload["1"]["10"]["reminderTitle"]        -> 发送者昵称
    payload["1"]["10"]["reminderContent"]      -> 文本内容
    payload["1"]["10"]["reminderContentType"]  -> 内容类型

这些字段名没有官方文档，必须靠本脚本收真实推送确认。脚本只读：连上 WebSocket
接收推送并把「脱敏后的原始结构」打进 ``service/data/xianyu-probe.json``，不做
任何回复、不修改服务端代码。

脱敏规则：senderUserId / cid / 昵称 / 文本内容 / 含 url·token·cookie·sid 的字段
一律替换为「前 4 位 + ``***``」（短值完全不露），保留键名与嵌套结构。

用法（在 ``service/`` 目录下）::

    uv run python scripts/xianyu_probe.py               # 收 3 条后退出
    uv run python scripts/xianyu_probe.py --limit 5     # 收 5 条
    uv run python scripts/xianyu_probe.py --timeout 60  # 最多等 60 秒

注意：脚本不自动开浏览器、不自动扫码；Cookie 从系统钥匙串读取（先用
``scripts/xianyu_login.py`` 保存）。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

_SERVICE_ROOT = Path(__file__).resolve().parents[1]
if str(_SERVICE_ROOT) not in sys.path:
    sys.path.insert(0, str(_SERVICE_ROOT))

# ruff: noqa: E402  —— 上面的 sys.path 引导必须先于这些 import 执行
import pyxianyu
from pyxianyu import XianyuLive
from pyxianyu.core.exceptions import XianyuError
from pyxianyu.utils.xianyu_utils import decrypt
from websockets.exceptions import WebSocketException

from xianyu.cookie_tools import (
    CookieParseError,
    cookie_string_for_pyxianyu,
    mask_cookie_string,
    parse_cookie_string,
    validate_xianyu_cookies,
)
from xianyu.credentials import XIANYU_COOKIE_SECRET, CredentialStoreError, default_secret_store

_DEFAULT_OUTPUT = _SERVICE_ROOT / "data" / "xianyu-probe.json"

#: 当前实现「猜」的字段路径（真实结构待本脚本校准）。
_FIELD_ASSUMPTIONS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("cid", ("1", "2")),
    ("senderUserId", ("1", "10", "senderUserId")),
    ("senderNick", ("1", "10", "reminderTitle")),
    ("text", ("1", "10", "reminderContent")),
    ("contentType", ("1", "10", "reminderContentType")),
)

#: 值需要脱敏的键名（小写精确匹配）。
_MASKED_KEYS = frozenset(
    {
        "cid",
        "senderuserid",
        "userid",
        "user_id",
        "nick",
        "sendername",
        "remindertitle",
        "remindercontent",
        "content",
        "text",
        "msgid",
        "messageid",
        "title",
        "pairfirst",
        "pairsecond",
        "sid",
        "token",
        "cookie",
        "appkey",
        "app-key",
    },
)

#: 键名含这些片段时也脱敏（URL 可能带签名，token/cookie 显然不能出日志）。
_MASKED_KEY_PARTS = ("url", "secret", "token", "cookie")

#: 已知的敏感字段路径（键名是数字，靠键名规则识别不到，必须按路径脱敏）。
_MASKED_PATHS: tuple[tuple[str, ...], ...] = (
    ("1", "2"),  # cid（会话 id）
)

#: reminderContentType 的映射是社区经验，未证实，只作为「推测」展示。
_CONTENT_TYPE_HINTS: dict[str, str] = {
    "1": "文本（推测）",
    "2": "图片（推测）",
}

#: 闲鱼的用户/会话 id 都以 "@goofish" 结尾，按后缀兜底脱敏（防止漏掉未预料的位置）。
_GOOFISH_ID_SUFFIX = "@goofish"

_ASSUMPTION_NOTE = (
    "字段路径来自当前实现（pyxianyu XianyuLive.handle_message）的推测，"
    "本文件用于用真实 payload 校准；所有敏感值已脱敏为前 4 位 + ***。"
)


class ProbeLimitReached(Exception):
    """已经收够 --limit 条推送，用它中断接收循环（内部信号）。"""


class ProbeTimeoutError(RuntimeError):
    """在 --timeout 内没有收够指定条数的推送。"""


@dataclass(slots=True)
class ProbeRecord:
    """一条推送的探测结果（已脱敏，可直接写 JSON）。"""

    index: int
    decode_mode: str
    decode_error: str
    cid: str
    sender: str
    nick: str
    text: str
    content_type_raw: object
    content_type_hint: str
    assumptions: tuple[tuple[str, bool], ...]
    payload: object
    envelope: dict[str, object]

    def to_json(self) -> dict[str, object]:
        return {
            "index": self.index,
            "decode": {"mode": self.decode_mode, "error": self.decode_error},
            "parsed": {
                "cid": self.cid,
                "senderUserId": self.sender,
                "senderNick": self.nick,
                "text": self.text,
                "contentTypeRaw": self.content_type_raw,
                "contentTypeHint": self.content_type_hint,
            },
            "fieldAssumptions": [
                {"field": name, "found": found} for name, found in self.assumptions
            ],
            "payloadMasked": self.payload,
            "envelopeMasked": self.envelope,
        }


# ---------------------------------------------------------------------------
# 脱敏
# ---------------------------------------------------------------------------


def _mask_text(value: str) -> str:
    """前 4 位 + ``***``；值不比 4 位长时一个字符也不露。"""
    if len(value) <= 4:
        return "***"
    return f"{value[:4]}***"


def _is_sensitive_key(key: str) -> bool:
    lowered = key.lower()
    if lowered in _MASKED_KEYS:
        return True
    return any(part in lowered for part in _MASKED_KEY_PARTS)


def _is_sensitive_value(path: tuple[str, ...], value: str) -> bool:
    """按路径或值的特征判断是否需要脱敏（覆盖数字键下的 cid 等）。"""
    if not path:
        return False
    return path in _MASKED_PATHS or value.endswith(_GOOFISH_ID_SUFFIX)


def _mask_payload(value: object, *, key: str = "", path: tuple[str, ...] = ()) -> object:
    """递归脱敏：保留键名与嵌套结构，只替换敏感字符串值。"""
    if isinstance(value, Mapping):
        return {
            str(item_key): _mask_payload(item, key=str(item_key), path=(*path, str(item_key)))
            for item_key, item in value.items()
        }
    if isinstance(value, list):
        return [
            _mask_payload(item, key=key, path=(*path, str(index)))
            for index, item in enumerate(value)
        ]
    if isinstance(value, str) and (_is_sensitive_key(key) or _is_sensitive_value(path, value)):
        return _mask_text(value)
    return value


def _replace_string(value: object, needle: str, placeholder: str) -> object:
    """把结构里与 needle 完全相同的字符串换成占位符（避免写进 base64 原文）。"""
    if isinstance(value, Mapping):
        return {
            str(item_key): _replace_string(item, needle, placeholder)
            for item_key, item in value.items()
        }
    if isinstance(value, list):
        return [_replace_string(item, needle, placeholder) for item in value]
    if isinstance(value, str) and value == needle:
        return placeholder
    return value


# ---------------------------------------------------------------------------
# 解析
# ---------------------------------------------------------------------------


def _dig(node: object, path: tuple[str, ...]) -> object:
    """按路径取嵌套值；路径中断（类型不符/缺键）返回 None。"""
    current: object = node
    for key in path:
        if not isinstance(current, Mapping):
            return None
        current = current.get(key)
    return current


def _string_at(node: object, path: tuple[str, ...]) -> str:
    value = _dig(node, path)
    return value if isinstance(value, str) else ""


def _extract_inner(message: Mapping[str, object]) -> tuple[str | None, str]:
    """取出 ``body.syncPushPackage.data[0].data`` 原文；不是推送帧则返回原因。"""
    body = message.get("body")
    if not isinstance(body, Mapping):
        return None, "缺少 body"
    package = body.get("syncPushPackage")
    if not isinstance(package, Mapping):
        return None, "没有 body.syncPushPackage（非推送帧）"
    items = package.get("data")
    if not isinstance(items, list) or not items:
        return None, "body.syncPushPackage.data 不是非空数组"
    first = items[0]
    if not isinstance(first, Mapping):
        return None, "syncPushPackage.data[0] 不是对象"
    inner = first.get("data")
    if not isinstance(inner, str):
        return None, "syncPushPackage.data[0].data 不是字符串"
    return inner, ""


def _decode_inner(inner: str) -> tuple[object | None, str, str]:
    """先按 JSON 解，失败再走 pyxianyu 的 decrypt（base64 + msgpack）。

    返回 (payload, 解码方式, 失败说明)。
    """
    stripped = inner.strip()
    try:
        return json.loads(stripped), "json", ""
    except json.JSONDecodeError:
        pass
    try:
        decrypted: str = decrypt(inner)
        return json.loads(decrypted), "decrypt(msgpack)", ""
    except Exception as exc:
        # 探测的是未知协议：任何解码失败都只记录、不中断（不是裸 except）。
        return None, "", f"JSON 与 decrypt 均失败：{type(exc).__name__}"


def _content_type_hint(raw: object) -> str:
    if raw is None:
        return "字段缺失"
    return _CONTENT_TYPE_HINTS.get(str(raw), "未知（待校准）")


def _assumption_hits(payload: object) -> tuple[tuple[str, bool], ...]:
    return tuple((name, _dig(payload, path) is not None) for name, path in _FIELD_ASSUMPTIONS)


def _sanitize_envelope(message: Mapping[str, object], inner_raw: str) -> dict[str, object]:
    """脱敏外层消息，并把内层 data 原文替换成占位符。"""
    masked = _mask_payload(message)
    if not isinstance(masked, dict):
        return {}
    replaced = _replace_string(masked, inner_raw, "<内层 data，已解码，见 payloadMasked>")
    return replaced if isinstance(replaced, dict) else masked


def _build_record(index: int, message: Mapping[str, object], inner_raw: str) -> ProbeRecord:
    payload, decode_mode, decode_error = _decode_inner(inner_raw)
    content_type = _dig(payload, ("1", "10", "reminderContentType"))
    return ProbeRecord(
        index=index,
        decode_mode=decode_mode,
        decode_error=decode_error,
        cid=_mask_text(_string_at(payload, ("1", "2"))),
        sender=_mask_text(_string_at(payload, ("1", "10", "senderUserId"))),
        nick=_mask_text(_string_at(payload, ("1", "10", "reminderTitle"))),
        text=_mask_text(_string_at(payload, ("1", "10", "reminderContent"))),
        content_type_raw=content_type,
        content_type_hint=_content_type_hint(content_type),
        assumptions=_assumption_hits(payload),
        payload=_mask_payload(payload) if payload is not None else None,
        envelope=_sanitize_envelope(message, inner_raw),
    )


# ---------------------------------------------------------------------------
# 打印
# ---------------------------------------------------------------------------


def _print_record(record: ProbeRecord, limit: int) -> None:
    print(f"\n[{record.index}/{limit}] 解码方式={record.decode_mode or '失败'}")
    if record.decode_error:
        print(f"  解码说明：{record.decode_error}")
    print(f"  cid={record.cid}")
    print(f"  发送者={record.sender}  昵称={record.nick}")
    print(f"  内容类型={record.content_type_raw!r}（{record.content_type_hint}）")
    print(f"  文本={record.text}")
    hits = "  ".join(f"{name}={'命中' if found else '缺失'}" for name, found in record.assumptions)
    print(f"  字段假设：{hits}")


def _print_assumptions() -> None:
    print("本脚本要校准的字段假设（来自当前实现，未证实）：")
    for name, path in _FIELD_ASSUMPTIONS:
        dotted = "payload" + "".join(f'["{part}"]' for part in path)
        print(f"  {dotted:<48} -> {name}")
    print(
        "每条推送会打印「命中/缺失」，完整脱敏结构写入 JSON"
        "（默认 service/data/xianyu-probe.json）。"
    )
    print("若推送被加密：先按 JSON 解析，失败再走 pyxianyu.decrypt（base64 + msgpack）。")


# ---------------------------------------------------------------------------
# 探测主体
# ---------------------------------------------------------------------------


# pyxianyu 没有类型标注，基类在 mypy 眼里是 Any；子类化是这里刻意的设计。
class ProbeLive(XianyuLive):  # type: ignore[misc]
    """在 pyxianyu 的接收循环上挂钩，记录脱敏后的推送结构。"""

    def __init__(
        self,
        cookies_str: str,
        *,
        limit: int,
        timeout_seconds: float,
    ) -> None:
        super().__init__(cookies_str)
        self.limit = limit
        self.timeout_seconds = timeout_seconds
        self.records: list[ProbeRecord] = []
        self.ignored_frames = 0
        self.limit_reached = False
        self.decode_failures = 0

    async def handle_message(self, message: dict[str, object], websocket: Any) -> None:
        """覆盖 pyxianyu 的消息回调：只记录，不回复、不改动任何状态。"""
        inner_raw, extract_error = _extract_inner(message)
        if inner_raw is None:
            self.ignored_frames += 1
            if self.ignored_frames <= 5:
                print(f"[跳过] 非推送帧（{extract_error}），累计 {self.ignored_frames} 条")
            return
        record = _build_record(len(self.records) + 1, message, inner_raw)
        self.records.append(record)
        if record.payload is None:
            self.decode_failures += 1
        _print_record(record, self.limit)
        if len(self.records) >= self.limit:
            self.limit_reached = True
            raise ProbeLimitReached

    async def _run_forever(self) -> None:
        await XianyuLive.main(self)

    async def probe(self) -> None:
        try:
            if self.timeout_seconds > 0:
                async with asyncio.timeout(self.timeout_seconds):
                    await self._run_forever()
            else:
                await self._run_forever()
        except ProbeLimitReached:
            return
        except TimeoutError as exc:
            if self.limit_reached:
                return
            raise ProbeTimeoutError(
                f"等待 {self.timeout_seconds:.0f} 秒仍未收够 {self.limit} 条推送"
                f"（已收到 {len(self.records)} 条）"
            ) from exc


# ---------------------------------------------------------------------------
# 输出
# ---------------------------------------------------------------------------


def _pyxianyu_version() -> str:
    return str(getattr(pyxianyu, "__version__", "unknown"))


def _found_fields(records: list[ProbeRecord]) -> dict[str, bool]:
    """汇总整批记录里每个假设字段是否命中过。"""
    found: dict[str, bool] = {}
    for name, _path in _FIELD_ASSUMPTIONS:
        found[name] = any(
            hit for record in records for field, hit in record.assumptions if field == name
        )
    return found


def _write_output(path: Path, probe: ProbeLive) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    found_map = _found_fields(probe.records)
    document: dict[str, object] = {
        "generatedAt": datetime.now(UTC).isoformat(),
        "note": _ASSUMPTION_NOTE,
        "pyxianyuVersion": _pyxianyu_version(),
        "requestedLimit": probe.limit,
        "received": len(probe.records),
        "decodeFailures": probe.decode_failures,
        "ignoredFrames": probe.ignored_frames,
        "fieldAssumptions": [
            {
                "field": name,
                "path": "payload" + "".join(f'["{part}"]' for part in path),
                "foundInProbe": found_map[name],
            }
            for name, path in _FIELD_ASSUMPTIONS
        ],
        "messages": [record.to_json() for record in probe.records],
    }
    path.write_text(json.dumps(document, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="xianyu_probe",
        description=(
            "闲鱼真实推送探测：接收若干条 WebSocket 推送，打印并保存脱敏后的 payload 结构，"
            "用于校准字段路径（只读，不回复）。"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "示例：\n"
            "  uv run python scripts/xianyu_probe.py\n"
            "  uv run python scripts/xianyu_probe.py --limit 5\n"
            "  uv run python scripts/xianyu_probe.py --limit 1 --timeout 30\n"
        ),
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=3,
        help="收到多少条真实推送后退出（默认 3）",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=180.0,
        help="最长等待秒数，0 表示一直等（默认 180）",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="脱敏 JSON 输出路径（默认 service/data/xianyu-probe.json）",
    )
    return parser


def _read_cookie_from_keychain() -> tuple[str | None, str]:
    """从系统钥匙串读 Cookie 字符串；失败返回 (None, 可读原因)。"""
    try:
        store = default_secret_store()
        raw = store.get(XIANYU_COOKIE_SECRET)
    except CredentialStoreError as exc:
        return None, f"读取系统钥匙串失败：{exc}"
    if not raw:
        return None, "钥匙串里没有闲鱼 Cookie，请先运行 scripts/xianyu_login.py 保存"
    return raw, ""


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    limit = int(args.limit)
    if limit < 1:
        print("[失败] --limit 必须 >= 1。", file=sys.stderr)
        return 2
    timeout_seconds = float(args.timeout)
    if timeout_seconds < 0:
        print("[失败] --timeout 不能为负数（0 表示不限时）。", file=sys.stderr)
        return 2
    output = Path(args.output) if args.output else _DEFAULT_OUTPUT

    raw, error = _read_cookie_from_keychain()
    if raw is None:
        print(f"[失败] {error}", file=sys.stderr)
        return 1
    try:
        cookies = parse_cookie_string(raw)
        validate_xianyu_cookies(cookies)
    except CookieParseError as exc:
        print(f"[失败] 已保存的 Cookie 无法使用：{exc}", file=sys.stderr)
        print("       请重新运行 scripts/xianyu_login.py 保存新的 Cookie。", file=sys.stderr)
        return 1

    cookie_string = cookie_string_for_pyxianyu(cookies)
    print("提示：探针会以你的账号连上闲鱼 WebSocket 并接收推送，不回复、不改动任何数据。")
    print("Cookie（脱敏）：" + mask_cookie_string(cookie_string))
    print(f"等待推送：最多收 {limit} 条，超时 {timeout_seconds:.0f} 秒。")
    _print_assumptions()

    probe = ProbeLive(cookie_string, limit=limit, timeout_seconds=timeout_seconds)
    exit_code = 0
    try:
        asyncio.run(probe.probe())
    except ProbeTimeoutError as exc:
        print(f"\n[失败] {exc}", file=sys.stderr)
        exit_code = 1
    except (XianyuError, WebSocketException, OSError, RuntimeError) as exc:
        print(f"\n[失败] 连接/接收闲鱼推送失败：{type(exc).__name__}: {exc}", file=sys.stderr)
        exit_code = 1
    except KeyboardInterrupt:
        print("\n[取消] 已手动中断，仍会写出已收到的记录。", file=sys.stderr)
        exit_code = 130

    try:
        written = _write_output(output, probe)
    except OSError as exc:
        print(f"[失败] 写入探测结果失败：{exc}", file=sys.stderr)
        return 2

    print(f"\n[完成] 收到 {len(probe.records)} 条推送，脱敏结构已写入 {written}")
    print(f"        解码失败 {probe.decode_failures} 条，忽略非推送帧 {probe.ignored_frames} 条。")
    if probe.records:
        found_map = _found_fields(probe.records)
        summary = "  ".join(
            f"{name}={'命中' if found else '缺失'}" for name, found in found_map.items()
        )
        print(f"        字段假设总览：{summary}")
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
