"""企业微信入站帧解析，转换为通道无关事件。"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from core.channel import ChannelAttachment, ChannelEvent
from wecom.models import WecomFrame
from wecom.protocol import strip_bot_mention

MAX_TEXT_CHARS = 512
_MEDIA_MIME_PREFIXES = {
    "image": "image/",
    "file": "application/octet-stream",
    "voice": "audio/",
    "video": "video/",
}


def _extract_attachment(part: Mapping[str, Any], media_type: str) -> ChannelAttachment | None:
    item = part.get(media_type)
    if not isinstance(item, Mapping):
        return None
    url = str(item.get("url") or "").strip()
    if not url:
        return None
    aes_key = str(item.get("aeskey") or item.get("aes_key") or "").strip()
    content_type = _MEDIA_MIME_PREFIXES.get(media_type, "")
    return ChannelAttachment(url=url, content_type=content_type, aes_key=aes_key)


def _attachments_from_body(body: Mapping[str, Any]) -> tuple[ChannelAttachment, ...]:
    msgtype = str(body.get("msgtype") or "")
    if msgtype in _MEDIA_MIME_PREFIXES:
        attachment = _extract_attachment(body, msgtype)
        return (attachment,) if attachment is not None else ()
    if msgtype == "mixed":
        item = body.get("mixed")
        if isinstance(item, Mapping):
            parts = item.get("msg_item")
            if isinstance(parts, list):
                found: list[ChannelAttachment] = []
                for part in parts:
                    if isinstance(part, Mapping) and part.get("msgtype") == "image":
                        attachment = _extract_attachment(part, "image")
                        if attachment is not None:
                            found.append(attachment)
                return tuple(found)
    return ()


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
    allow_single_chat: bool = False,
) -> ChannelEvent | None:
    frame = raw if isinstance(raw, WecomFrame) else WecomFrame.model_validate(raw)
    if frame.cmd != "aibot_msg_callback":
        return None
    body = frame.body
    chattype = str(body.get("chattype") or "")
    if chattype == "group":
        chat_id = str(body.get("chatid") or "")
        if not chat_id or chat_id != target_chat_id:
            return None
        is_group = True
    elif chattype == "single" and allow_single_chat:
        sender_obj = body.get("from")
        chat_id = str(
            body.get("chatid")
            or (sender_obj.get("userid") if isinstance(sender_obj, Mapping) else "")
            or ""
        )
        if not chat_id:
            return None
        is_group = False
    else:
        return None
    if bot_id and str(body.get("aibotid") or "") != bot_id:
        return None
    sender = body.get("from")
    sender_id = str(sender.get("userid") or "") if isinstance(sender, Mapping) else ""
    msg_id = str(body.get("msgid") or "")
    if not sender_id or not msg_id:
        return None
    text = strip_bot_mention(_text_from_body(body), bot_name)
    attachments = _attachments_from_body(body)
    return ChannelEvent(
        channel="wecom",
        event_id=msg_id,
        conversation_id=chat_id,
        sender_id=sender_id,
        text=text,
        attachments=attachments,
        is_group=is_group,
        reply_token=frame.req_id,
        raw_type=str(body.get("msgtype") or ""),
    )
