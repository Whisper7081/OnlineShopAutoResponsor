"""QQ 事件推送解析（webhook → 指令事件）。

官方事件推送到回调地址的报文形如：
`{"op":0,"id":"...","t":"GROUP_AT_MESSAGE_CREATE","d":{"id":"...","content":"...",
"group_openid":"...","author":{"member_openid":"...","id":"..."}}}`

本模块只做「报文 → 内部事件」的纯解析，不触网、不依赖 FastAPI。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from qq.models import QQWebhookEvent

#: 需要处理的事件类型：群里 @机器人 的消息（不同版本/场景两种命名）。
GROUP_MESSAGE_EVENT_TYPES: frozenset[str] = frozenset(
    {"GROUP_AT_MESSAGE_CREATE", "GROUP_MESSAGE_CREATE"}
)

#: 回调整地址校验事件的 op 值（需要 Ed25519 签名，见 docs/qq-bot.md）。
VALIDATION_OP = 13

#: 消息文本的最大处理长度，避免异常大的报文进入解析与审计。
MAX_TEXT_CHARS = 512


@dataclass(frozen=True, slots=True)
class QQCommandEvent:
    """一条待处理的群指令事件。"""

    event_type: str
    event_id: str
    sender_id: str
    group_openid: str
    text: str

    @property
    def sender_known(self) -> bool:
        return bool(self.sender_id)


def parse_command_event(event: QQWebhookEvent) -> QQCommandEvent | None:
    """把 webhook 报文解析成指令事件；不支持的报文返回 None。"""
    if event.op != 0 or event.t not in GROUP_MESSAGE_EVENT_TYPES:
        return None

    data: Mapping[str, Any] = event.d or {}
    author_raw = data.get("author")
    author: Mapping[str, Any] = author_raw if isinstance(author_raw, Mapping) else {}

    group_openid = str(data.get("group_openid") or "")
    sender_id = str(author.get("member_openid") or author.get("id") or "")
    event_id = str(data.get("id") or event.id)
    text = str(data.get("content") or "")[:MAX_TEXT_CHARS]
    if not group_openid or not sender_id or not event_id:
        return None
    return QQCommandEvent(
        event_type=event.t,
        event_id=event_id,
        sender_id=sender_id,
        group_openid=group_openid,
        text=text,
    )
