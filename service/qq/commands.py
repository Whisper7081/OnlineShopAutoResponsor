"""QQ 群指令解析（纯函数，不做 IO）。

支持的指令（见 AGENTS.md §5.7）：
- `pause {buyer_id}`        暂停自动回复
- `resume {buyer_id}`       恢复自动回复
- `status {buyer_id}`       查询会话状态
- `reply {buyer_id} {内容}`  真人接管：把内容代发到闲鱼该买家，并记为真人回复 + 暂停自动回复
- `note {buyer_id} {内容}`   真人接管：只登记真人口径（真人已在闲鱼侧发过），并暂停自动回复
- `copysend {buyer_id} {内容}` 原样转发：把这条指令后面的文字（以及随消息附带的图片）原样发给
  该买家，记为真人回复并暂停自动回复；文字可为空但必须有图片。

宽容处理：允许 `/` 或 `／` 前缀、大小写不敏感、容忍 QQ 的 `<@!xxx>` 前缀 @ 标记。
群里的普通聊天（不带前缀且首个词不是指令）返回 `NOT_COMMAND`，**不当指令处理也不审计**，
避免群里每一句话都写一条审计。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum

from core.intent import BUYER_ID_PATTERN, MAX_CONTENT_CHARS

#: QQ 消息里 @机器人 的标记前缀（形如 `<@!123456>`）。
_LEADING_MENTION = re.compile(r"^\s*(?:<@!?[^>]{1,64}>\s*)+")

#: 全角/半角指令前缀。
_SLASHES = ("/", "／")

#: 需要「买家 ID + 内容」的指令。
_CONTENT_KINDS = frozenset({"reply", "note"})

#: 会改变会话状态的指令（help/invalid/not_command 不算）。
_ACTIONABLE_KINDS = frozenset(
    {"pause", "resume", "status", "reply", "note", "copysend"}
)


class CommandKind(StrEnum):
    PAUSE = "pause"
    RESUME = "resume"
    STATUS = "status"
    REPLY = "reply"
    NOTE = "note"
    COPY_SEND = "copysend"
    HELP = "help"
    INVALID = "invalid"
    NOT_COMMAND = "not_command"


@dataclass(frozen=True, slots=True)
class Command:
    """解析结果；`error` 仅在 INVALID 时有值，`content` 仅 reply/note 有值。"""

    kind: CommandKind
    buyer_id: str | None = None
    content: str | None = None
    error: str | None = None

    @property
    def is_actionable(self) -> bool:
        return self.kind.value in _ACTIONABLE_KINDS


_VERBS: dict[str, CommandKind] = {
    "pause": CommandKind.PAUSE,
    "resume": CommandKind.RESUME,
    "status": CommandKind.STATUS,
    "reply": CommandKind.REPLY,
    "note": CommandKind.NOTE,
    "copysend": CommandKind.COPY_SEND,
    "help": CommandKind.HELP,
    "帮助": CommandKind.HELP,
    "指令": CommandKind.HELP,
}

USAGE_TEXT = (
    "可用指令：\n"
    "pause {buyer_id} — 暂停该会话自动回复\n"
    "resume {buyer_id} — 恢复自动回复\n"
    "status {buyer_id} — 查询会话状态\n"
    "reply {buyer_id} {内容} — 代发到闲鱼该买家，并记为真人回复（自动暂停）\n"
    "note {buyer_id} {内容} — 只登记真人口径（自行在闲鱼已回复）\n"
    "copysend {buyer_id} {内容} — 原样转发这条消息的文字+图片给该买家（自动暂停）\n"
    "说明：指令仅限 QQ_ADMIN_USER_IDS 白名单；也可加 / 前缀。"
)


def strip_leading_mentions(text: str) -> str:
    """去掉消息开头的 @机器人 标记。"""
    return _LEADING_MENTION.sub("", text)


def _clean_input(text: str) -> tuple[str, bool]:
    """去 @标记与 `/` 前缀；返回 (剩余文本, 是否显式带前缀)。"""
    cleaned = strip_leading_mentions(text or "").strip()
    explicit = bool(cleaned) and cleaned[0] in _SLASHES
    if explicit:
        cleaned = cleaned[1:].strip()
    return cleaned, explicit


def parse_command(text: str) -> Command:
    """把一条群消息文本解析成指令；无法识别时返回 NOT_COMMAND/INVALID。"""
    cleaned, explicit = _clean_input(text)
    if not cleaned:
        if explicit:
            return Command(kind=CommandKind.INVALID, error="缺少指令名")
        return Command(kind=CommandKind.NOT_COMMAND)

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

    buyer_id = parts[1]
    if not BUYER_ID_PATTERN.match(buyer_id):
        return Command(
            kind=CommandKind.INVALID,
            error="buyer_id 只允许字母/数字/下划线/点/横线/@，且不超过 64 字符",
        )

    if kind.value in _CONTENT_KINDS:
        if len(parts) < 3:
            return Command(
                kind=CommandKind.INVALID,
                error=f"缺少内容，用法：{kind.value} {buyer_id} <内容>",
            )
        content = " ".join(parts[2:]).strip()
        if len(content) > MAX_CONTENT_CHARS:
            return Command(
                kind=CommandKind.INVALID,
                error=f"内容过长（上限 {MAX_CONTENT_CHARS} 字）",
            )
        return Command(kind=kind, buyer_id=buyer_id, content=content)

    if kind is CommandKind.COPY_SEND:
        # 文字可以为空（只转发图片），但 buyer_id 必填；是否真有内容由 dispatcher 结合附件校验
        content = " ".join(parts[2:]).strip()
        if len(content) > MAX_CONTENT_CHARS:
            return Command(
                kind=CommandKind.INVALID,
                error=f"内容过长（上限 {MAX_CONTENT_CHARS} 字）",
            )
        return Command(kind=kind, buyer_id=buyer_id, content=content)

    if len(parts) > 2:
        return Command(
            kind=CommandKind.INVALID,
            error="参数过多：buyer_id 不能包含空格",
        )
    return Command(kind=kind, buyer_id=buyer_id)