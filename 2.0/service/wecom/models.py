"""企业微信智能机器人协议模型。"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class WecomFrame(BaseModel):
    model_config = ConfigDict(extra="ignore")

    cmd: str = ""
    headers: dict[str, Any] = Field(default_factory=dict)
    body: dict[str, Any] = Field(default_factory=dict)
    errcode: int | None = None
    errmsg: str = ""

    @property
    def req_id(self) -> str:
        value = self.headers.get("req_id", "")
        return value if isinstance(value, str) else ""


class WecomStatusView(BaseModel):
    configured: bool
    bot_configured: bool
    webhook_configured: bool
    callback_configured: bool = False
    target_chat_configured: bool
    admin_count: int
    commands_ready: bool
    ws_enabled: bool
    ws_connected: bool
    last_ws_event_at: str | None = None
    last_ws_error: str | None = None
    notify_transport: str
    transport: str
