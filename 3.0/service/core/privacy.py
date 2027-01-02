"""日志与审计的集中脱敏，不依赖适配器或 Agent。"""

import re
from collections.abc import Mapping
from typing import Any

_PATTERNS = (
    (re.compile(r"https?://[^\s<>]+", re.I), "[链接已隐藏]"),
    (re.compile(r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}", re.I), "[邮箱已隐藏]"),
    (re.compile(r"(?<!\d)(?:\+?86[- ]?)?1[3-9](?:[- ]?\d){9}(?!\d)"), "[电话已隐藏]"),
    (re.compile(r"(?<!\d)\d{11,}(?:[Xx])?(?!\d)"), "[号码已隐藏]"),
    (
        re.compile(
            r"(?:收货地址|详细地址|地址|收件人|联系人|姓名|微信号|手机号)\s*[:：=]?[^\n，,。;；]+"
        ),
        "[个人信息已隐藏]",
    ),
    (re.compile(r"(?:bearer\s+|sk-)[A-Za-z0-9_.-]+", re.I), "[凭据已隐藏]"),
    (
        re.compile(
            r"(?:cookie|token|api[_ -]?key|appsecret|authorization)\s*[:=：]\s*[^\s,;]+", re.I
        ),
        "[凭据已隐藏]",
    ),
)
_PRIVATE_KEYS = frozenset(
    {
        "text",
        "content",
        "reply",
        "last_human_reply",
        "last_message",
        "cookie",
        "token",
        "secret",
        "api_key",
        "authorization",
        "webhook_url",
        "password",
        "address",
        "phone",
        "email",
        "qr",
        "qrcode",
    }
)


def safe_text(text: str) -> str:
    for pattern, replacement in _PATTERNS:
        text = pattern.sub(replacement, text)
    return text[:500]


def safe_fields(value: Mapping[str, Any], *, depth: int = 0) -> dict[str, Any]:
    if depth > 5:
        return {}
    result: dict[str, Any] = {}
    for key, item in value.items():
        if key.lower() in _PRIVATE_KEYS or any(
            word in key.lower() for word in ("secret", "password", "cookie", "token")
        ):
            result[key] = "[已隐藏]"
        elif isinstance(item, str):
            result[key] = safe_text(item)
        elif isinstance(item, Mapping):
            result[key] = safe_fields(item, depth=depth + 1)
        elif isinstance(item, (bool, int, float)) or item is None:
            result[key] = item
        elif isinstance(item, (list, tuple)):
            result[key] = [
                safe_fields(v, depth=depth + 1)
                if isinstance(v, Mapping)
                else safe_text(v)
                if isinstance(v, str)
                else v
                if isinstance(v, (bool, int, float)) or v is None
                else "[已隐藏]"
                for v in item[:30]
            ]
    return result
