"""QQ 群指令解析（纯函数，不做 IO）。

支持的指令（见 AGENTS.md §5.7）：
- `resume {buyer_id}` 恢复自动回复
- `pause {buyer_id}`  暂停自动回复
- `status {buyer_id}` 查询会话状态

宽容处理：允许 `/` 或 `／` 前缀、大小写不敏感、容忍 QQ 的 `<@!xxx>` 前缀 @ 标记。
群里的普通聊天（不带前缀且首个词不是指令）返回 `NOT_COMMAND`，**不当指令处理也不审计**，
避免群里每一句话都写一条审计。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum

#: buyer_id 允许的字符集与长度；限制来源是为了避免把任意文本写进审计/日志。
BUYER_ID_PATTERN = re.compile(r"^[A-Za-z0-9_.@-]{1,64}$")

#: QQ 消息里 @机器人 的标记前缀（形如 `<@!123456>`）。
_LEADING_MENTION = re.compile(r"^\s*(?:<@!?[^>]{1,64}>\s*)+")

#: 全角/半角指令前缀。
_SLASHES = ("/", "／")


class CommandKind(StrEnum):
    PAUSE = "pause"
    RESUME = "resume"
    STATUS = "status"
    HELP = "help"
    INVALID = "invalid"
    NOT_COMMAND = "not_command"


@dataclass(frozen=True, slots=True)
class Command:
    """解析结果；`error` 仅在 INVALID 时有值。"""

    kind: CommandKind
    buyer_id: str | None = None
    error: str | None = None

    @property
    def is_actionable(self) -> bool:
        return self.kind in (CommandKind.PAUSE, CommandKind.RESUME, CommandKind.STATUS)


_VERBS: dict[str, CommandKind] = {
    "pause": CommandKind.PAUSE,
    "resume": CommandKind.RESUME,
    "status": CommandKind.STATUS,
    "help": CommandKind.HELP,
    "帮助": CommandKind.HELP,
    "指令": CommandKind.HELP,
}

USAGE_TEXT = (
    "可用指令：\n"
    "pause {buyer_id} — 暂停该会话自动回复\n"
    "resume {buyer_id} — 恢复自动回复\n"
    "status {buyer_id} — 查询会话状态\n"
    "说明：指令仅限 QQ_ADMIN_USER_IDS 白名单；也可加 / 前缀。"
)


def strip_leading_mentions(text: str) -> str:
    """去掉消息开头的 @机器人 标记。"""
    return _LEADING_MENTION.sub("", text)


def parse_command(text: str) -> Command:
    """把一条群消息文本解析成指令；无法识别时返回 NOT_COMMAND/INVALID。"""
    cleaned = strip_leading_mentions(text or "").strip()
    if not cleaned:
        return Command(kind=CommandKind.NOT_COMMAND)

    explicit = cleaned[0] in _SLASHES
    if explicit:
        cleaned = cleaned[1:].strip()
        if not cleaned:
            return Command(kind=CommandKind.INVALID, error="缺少指令名")

    parts = cleaned.split()
    kind = _VERBS.get(parts[0].lower())
    if kind is None:
        if explicit:
            return Command(kind=CommandKind.INVALID, error=f"未知指令：{parts[0]}")
        return Command(kind=CommandKind.NOT_COMMAND)

    if kind is CommandKind.HELP:
        return Command(kind=kind)

    if len(parts) == 1:
        return Command(
            kind=CommandKind.INVALID,
            error=f"缺少买家 ID，用法：{kind.value} <buyer_id>",
        )
    if len(parts) > 2:
        return Command(
            kind=CommandKind.INVALID,
            error="参数过多：buyer_id 不能包含空格",
        )

    buyer_id = parts[1]
    if not BUYER_ID_PATTERN.match(buyer_id):
        return Command(
            kind=CommandKind.INVALID,
            error="buyer_id 只允许字母/数字/下划线/点/横线/@，且不超过 64 字符",
        )
    return Command(kind=kind, buyer_id=buyer_id)
