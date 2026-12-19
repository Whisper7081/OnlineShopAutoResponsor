"""企业微信入站帧解析，转换为通道无关事件。"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from core.channel import ChannelEvent
from wecom.models import WecomFrame
from wecom.protocol import strip_bot_mention

MAX_TEXT_CHARS = 512


def _text_from_body(body: Mapping[str, Any]) -> str:
    msgtype = str(body.get("msgtype") or "")
    if msgtype == "text":
        item = body.get("text")
        if isinstance(item, Mapping):
            return str(item.get("content") or "")[:MAX_TEXT_CHARS]
    if msgtype == "mixed":
        item = body.get("mixed")
        if isinstance(item, Mapping):
            parts = item.get("msg_item")
            if isinstance(parts, list):
                texts = [
                    str(part.get("text", {}).get("content") or "")
                    for part in parts
                    if isinstance(part, Mapping)
                    and part.get("msgtype") == "text"
                    and isinstance(part.get("text"), Mapping)
                ]
                return "\n".join(texts)[:MAX_TEXT_CHARS]
    return ""


def parse_message(
    raw: Mapping[str, Any] | WecomFrame,
    *,
    target_chat_id: str,
    bot_id: str = "",
    bot_name: str = "",
) -> ChannelEvent | None:
    frame = raw if isinstance(raw, WecomFrame) else WecomFrame.model_validate(raw)
    if frame.cmd != "aibot_msg_callback":
        return None
    body = frame.body
    if str(body.get("chattype") or "") != "group":
        return None
    chat_id = str(body.get("chatid") or "")
    if not chat_id or chat_id != target_chat_id:
        return None
    if bot_id and str(body.get("aibotid") or "") != bot_id:
        return None
    sender = body.get("from")
    sender_id = str(sender.get("userid") or "") if isinstance(sender, Mapping) else ""
    msg_id = str(body.get("msgid") or "")
    if not sender_id or not msg_id:
        return None
    text = strip_bot_mention(_text_from_body(body), bot_name)
    return ChannelEvent(
        channel="wecom",
        event_id=msg_id,
        conversation_id=chat_id,
        sender_id=sender_id,
        text=text,
        is_group=True,
        reply_token=frame.req_id,
        raw_type=str(body.get("msgtype") or ""),
    )
