"""QQ 兼容导出；通用指令解析实现位于 core.commands。"""

from core.commands import (
    BUYER_TARGET_PATTERN,
    MAX_CONTENT_CHARS,
    QUOTED_BUYER_TARGET_PATTERN,
    USAGE_TEXT,
    Command,
    CommandKind,
    parse_command,
    strip_leading_mentions,
)

__all__ = [
    "BUYER_TARGET_PATTERN",
    "MAX_CONTENT_CHARS",
    "QUOTED_BUYER_TARGET_PATTERN",
    "USAGE_TEXT",
    "Command",
    "CommandKind",
    "parse_command",
    "strip_leading_mentions",
]
