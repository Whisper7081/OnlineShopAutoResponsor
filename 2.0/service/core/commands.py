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

from core.intent import (
    BUYER_TARGET_PATTERN,
    MAX_CONTENT_CHARS,
    QUOTED_BUYER_TARGET_PATTERN,
)

#: QQ 消息里 @机器人 的标记前缀（形如 `<@!123456>`）。
_LEADING_MENTION = re.compile(r"^\s*(?:<@!?[^>]{1,64}>\s*)+")

#: 全角/半角指令前缀。
_SLASHES = ("/", "／")

#: 需要「买家 ID + 内容」的指令。
_CONTENT_KINDS = frozenset({"reply", "note"})

#: 会改变会话状态的指令（help/invalid/not_command 不算）。
_ACTIONABLE_KINDS = frozenset(
    {"pause", "resume", "status", "reply", "note", "copysend", "takeover"}
)


class CommandKind(StrEnum):
    PAUSE = "pause"
    RESUME = "resume"
    STATUS = "status"
    REPLY = "reply"
    NOTE = "note"
    COPY_SEND = "copysend"
    TAKEOVER = "takeover"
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
    target_is_quoted: bool = False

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
    "takeover": CommandKind.TAKEOVER,
    "接管": CommandKind.TAKEOVER,
    "help": CommandKind.HELP,
    "帮助": CommandKind.HELP,
    "指令": CommandKind.HELP,
}

USAGE_TEXT = (
    "可用指令：\n"
    "pause {买家昵称或buyer_id} — 暂停该会话自动回复\n"
    "resume {买家昵称或buyer_id} — 恢复自动回复\n"
    "status {买家昵称或buyer_id} — 查询会话状态\n"
    "reply {买家昵称或buyer_id} {内容} — 代发到闲鱼该买家，并记为真人回复（自动暂停）\n"
    "note {买家昵称或buyer_id} {内容} — 只登记真人口径（自行在闲鱼已回复）\n"
    "copysend {买家昵称或buyer_id} {内容} — 原样转发这条消息的文字+图片给该买家（自动暂停）\n"
    "takeover {买家昵称或buyer_id} — 切换当前渠道接管该买家（避免多渠道回复冲突）\n"
    '说明：买家昵称支持中文（含空格时用双引号包裹，如 "小 明"）；指令仅限白名单，也可加 / 前缀。'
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


def _extract_target_and_rest(rest: str) -> tuple[str | None, str, bool, str | None]:
    """从指令参数中提取买家目标（支持中文昵称与引号包裹的带空格昵称）与剩余内容."""
    stripped = rest.lstrip()
    if stripped.startswith(('"', "“")):
        open_q = stripped[0]
        close_q = '"' if open_q == '"' else "”"
        end = stripped.find(close_q, 1)
        if end == -1 and open_q == "“":
            end = stripped.find('"', 1)
        if end == -1:
            return None, "", True, "买家昵称引号未闭合"
        target = stripped[1:end].strip()
        remaining = stripped[end + 1 :].strip()
        if not target or not QUOTED_BUYER_TARGET_PATTERN.match(target):
            return (
                None,
                "",
                True,
                "买家昵称或 ID 不能为空、不能包含斜杠或控制字符，且不超过 64 字符",
            )
        return target, remaining, True, None

    pieces = stripped.split(maxsplit=1)
    target = pieces[0]
    remaining = pieces[1].strip() if len(pieces) > 1 else ""
    if not BUYER_TARGET_PATTERN.match(target):
        return (
            None,
            "",
            False,
            "买家昵称或 ID 不能包含斜杠/控制字符，且不超过 64 字符",
        )
    return target, remaining, False, None


def parse_command(text: str) -> Command:
    """把一条群消息文本解析成指令；无法识别时返回 NOT_COMMAND/INVALID。"""
    cleaned, explicit = _clean_input(text)
    if not cleaned:
        if explicit:
            return Command(kind=CommandKind.INVALID, error="缺少指令名")
        return Command(kind=CommandKind.NOT_COMMAND)

    head_parts = cleaned.split(maxsplit=1)
    kind = _VERBS.get(head_parts[0].lower())
    if kind is None:
        if explicit:
            return Command(kind=CommandKind.INVALID, error=f"未知指令：{head_parts[0]}")
        return Command(kind=CommandKind.NOT_COMMAND)

    if kind is CommandKind.HELP:
        return Command(kind=kind)

    rest = head_parts[1] if len(head_parts) > 1 else ""
    if not rest.strip():
        return Command(
            kind=CommandKind.INVALID,
            error=f"缺少买家 ID 或昵称，用法：{kind.value} <买家昵称或buyer_id>",
        )

    buyer_id, remaining, is_quoted, target_error = _extract_target_and_rest(rest)
    if target_error is not None or buyer_id is None:
        return Command(kind=CommandKind.INVALID, error=target_error or "买家参数不合法")

    if kind.value in _CONTENT_KINDS:
        if not remaining:
            return Command(
                kind=CommandKind.INVALID,
                error=f"缺少内容，用法：{kind.value} {buyer_id} <内容>",
            )
        content = " ".join(remaining.split()).strip()
        if len(content) > MAX_CONTENT_CHARS:
            return Command(
                kind=CommandKind.INVALID,
                error=f"内容过长（上限 {MAX_CONTENT_CHARS} 字）",
            )
        return Command(kind=kind, buyer_id=buyer_id, content=content, target_is_quoted=is_quoted)

    if kind is CommandKind.COPY_SEND:
        # 文字可以为空（只转发图片），但 buyer_id 必填；是否真有内容由 dispatcher 结合附件校验
        content = " ".join(remaining.split()).strip()
        if len(content) > MAX_CONTENT_CHARS:
            return Command(
                kind=CommandKind.INVALID,
                error=f"内容过长（上限 {MAX_CONTENT_CHARS} 字）",
            )
        return Command(kind=kind, buyer_id=buyer_id, content=content, target_is_quoted=is_quoted)

    if remaining:
        return Command(
            kind=CommandKind.INVALID,
            error='参数过多：买家昵称含空格时请用双引号包裹，例如 pause "小 明"',
        )
    return Command(kind=kind, buyer_id=buyer_id, target_is_quoted=is_quoted)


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
