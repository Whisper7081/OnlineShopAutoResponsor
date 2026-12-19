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
#: 单条消息最多处理的图片附件数（超出的忽略，避免刷屏）。
MAX_ATTACHMENTS = 4


@dataclass(frozen=True, slots=True)
class QQAttachment:
    """群消息附带的图片（官方 `d.attachments`）；url 由 QQ 侧签发，可能有时效。"""

    url: str
    width: int = 0
    height: int = 0
    content_type: str = ""

    @property
    def is_image(self) -> bool:
        return not self.content_type or "image" in self.content_type.lower()


@dataclass(frozen=True, slots=True)
class QQCommandEvent:
    """一条待处理的群指令事件。"""

    event_type: str
    event_id: str
    sender_id: str
    group_openid: str
    text: str
    attachments: tuple[QQAttachment, ...] = ()

    @property
    def sender_known(self) -> bool:
        return bool(self.sender_id)

    @property
    def image_attachments(self) -> tuple[QQAttachment, ...]:
        return tuple(item for item in self.attachments if item.is_image)


def _as_non_negative_int(value: object) -> int:
    if isinstance(value, bool):
        return 0
    if isinstance(value, int):
        return max(value, 0)
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return 0


def _parse_attachments(raw: object) -> tuple[QQAttachment, ...]:
    """解析官方 `d.attachments`；只保留图片，字段缺失按 0 处理。"""
    if not isinstance(raw, list):
        return ()
    parsed: list[QQAttachment] = []
    for item in raw:
        if not isinstance(item, Mapping):
            continue
        url = str(item.get("url") or "").strip()
        if not url:
            continue
        attachment = QQAttachment(
            url=url,
            width=_as_non_negative_int(item.get("width")),
            height=_as_non_negative_int(item.get("height")),
            content_type=str(item.get("content_type") or ""),
        )
        if not attachment.is_image:
            continue
        parsed.append(attachment)
        if len(parsed) >= MAX_ATTACHMENTS:
            break
    return tuple(parsed)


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
        attachments=_parse_attachments(data.get("attachments")),
    )
