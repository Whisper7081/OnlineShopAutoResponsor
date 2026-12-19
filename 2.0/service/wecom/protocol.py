"""企业微信智能机器人 WebSocket 帧纯函数。"""

from __future__ import annotations

import json
import uuid

DEFAULT_WS_URL = "wss://openws.work.weixin.qq.com"
MAX_TEXT_BYTES = 20_480


def new_req_id() -> str:
    return uuid.uuid4().hex


def strip_bot_mention(text: str, bot_name: str = "") -> str:
    value = text.lstrip()
    if bot_name:
        name = bot_name.strip()
        if name and value.startswith(name):
            value = value[len(name) :].lstrip(" \t\r\n,:：，")
    return value.strip()


def truncate_utf8(text: str, limit: int = MAX_TEXT_BYTES) -> str:
    if limit <= 0:
        return ""
    encoded = text.encode("utf-8")
    if len(encoded) <= limit:
        return text
    clipped = encoded[:limit]
    while clipped:
        try:
            return clipped.decode("utf-8")
        except UnicodeDecodeError:
            clipped = clipped[:-1]
    return ""


def frame(cmd: str, body: dict[str, object], *, req_id: str | None = None) -> str:
    headers: dict[str, str] = {}
    if req_id:
        headers["req_id"] = req_id
    return json.dumps({"cmd": cmd, "headers": headers, "body": body}, ensure_ascii=False)


def subscribe_frame(bot_id: str, secret: str, *, req_id: str | None = None) -> str:
    return frame("aibot_subscribe", {"bot_id": bot_id, "secret": secret}, req_id=req_id)


def respond_frame(req_id: str, text: str, *, finish: bool = True) -> str:
    body: dict[str, object] = {
        "msgtype": "stream",
        "stream": {"id": req_id, "finish": finish, "content": truncate_utf8(text)},
    }
    return frame("aibot_respond_msg", body, req_id=req_id)


def send_frame(
    chat_id: str, text: str, *, chat_type: int = 2, req_id: str | None = None
) -> str:
    body: dict[str, object] = {
        "chatid": chat_id,
        "chat_type": chat_type,
        "msgtype": "markdown",
        "markdown": {"content": truncate_utf8(text)},
    }
    return frame("aibot_send_msg", body, req_id=req_id or new_req_id())


def upload_media_init_frame(
    media_type: str,
    filename: str,
    total_size: int,
    total_chunks: int,
    md5: str,
    *,
    req_id: str | None = None,
) -> str:
    body: dict[str, object] = {
        "type": media_type,
        "filename": filename,
        "total_size": total_size,
        "total_chunks": total_chunks,
        "md5": md5,
    }
    return frame("aibot_upload_media_init", body, req_id=req_id or new_req_id())


def upload_media_chunk_frame(
    upload_id: str,
    chunk_index: int,
    base64_data: str,
    *,
    req_id: str | None = None,
) -> str:
    body: dict[str, object] = {
        "upload_id": upload_id,
        "chunk_index": chunk_index,
        "base64_data": base64_data,
    }
    return frame("aibot_upload_media_chunk", body, req_id=req_id or new_req_id())


def upload_media_finish_frame(upload_id: str, *, req_id: str | None = None) -> str:
    return frame(
        "aibot_upload_media_finish", {"upload_id": upload_id}, req_id=req_id or new_req_id()
    )


def send_media_frame(
    chat_id: str,
    media_type: str,
    media_id: str,
    *,
    chat_type: int = 2,
    req_id: str | None = None,
) -> str:
    body: dict[str, object] = {
        "chatid": chat_id,
        "chat_type": chat_type,
        "msgtype": media_type,
        media_type: {"media_id": media_id},
    }
    return frame("aibot_send_msg", body, req_id=req_id or new_req_id())


def respond_media_frame(req_id: str, media_type: str, media_id: str) -> str:
    body: dict[str, object] = {
        "msgtype": media_type,
        media_type: {"media_id": media_id},
    }
    return frame("aibot_respond_msg", body, req_id=req_id)
