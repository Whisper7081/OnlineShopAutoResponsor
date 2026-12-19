"""个人微信状态接口模型。"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class WechatStatusView(BaseModel):
    """GET /api/wechat/status；不返回 token、二维码或联系人标识。"""

    configured: bool
    notify_target_count: int = 0
    logged_in: bool = False
    ready: bool = False
    last_error: str | None = None
    commands_ready: bool = False
    admin_count: int = 0


class WechatInboundEvent(BaseModel):
    """个人微信桥接转发的入站消息；不包含二维码或登录态。"""

    model_config = ConfigDict(extra="forbid")

    event_id: str = Field(min_length=1, max_length=256)
    conversation_kind: Literal["room", "contact"]
    conversation_id: str = Field(min_length=1, max_length=128)
    conversation_name: str = Field(default="", max_length=256)
    conversation_alias: str = Field(default="", max_length=256)
    sender_id: str = Field(min_length=1, max_length=128)
    sender_name: str = Field(default="", max_length=256)
    text: str = Field(default="", max_length=4096)
    mentioned_self: bool = False
    msg_type: str = Field(default="text", max_length=32)


class WechatEventResponse(BaseModel):
    ok: bool = True
    handled: bool = False
    reason: str | None = None
    reply: str | None = None


class WechatLogoutResponse(BaseModel):
    ok: bool = True
