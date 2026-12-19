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
