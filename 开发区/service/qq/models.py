"""QQ 官方 Bot API 的数据结构。

外部 JSON（token 响应、webhook 事件）一律用 Pydantic 模型承载并宽容解析，
内部结果用冻结 dataclass；本模块不依赖 FastAPI / agent 层。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

#: QQ 未返回 expires_in 时的保守默认值（秒）。
DEFAULT_TOKEN_TTL_SECONDS = 7200

#: 官方文档约定的群消息文本类型；主动推送（无被动回复 msg_id）用 0。
MSG_TYPE_TEXT = 0


class AccessTokenResponse(BaseModel):
    """`POST {token_url}` 的成功响应。

    注意：官方返回的 `expires_in` 是**字符串**（如 `"7200"`），这里显式容忍多种形态。
    """

    model_config = ConfigDict(extra="ignore")

    access_token: str = ""
    expires_in: int | float | str = DEFAULT_TOKEN_TTL_SECONDS

    @property
    def ttl_seconds(self) -> int:
        """把 `expires_in` 归一为秒数；非法值退回保守默认值。"""
        try:
            seconds = float(self.expires_in)
        except (TypeError, ValueError):
            return DEFAULT_TOKEN_TTL_SECONDS
        if seconds <= 0:
            return DEFAULT_TOKEN_TTL_SECONDS
        return int(seconds)


class AccessTokenErrorBody(BaseModel):
    """取 token 失败的响应体；只用于拼错误信息，不含凭据。"""

    model_config = ConfigDict(extra="ignore")

    code: int | str | None = None
    message: str = ""


class SendMessageResponse(BaseModel):
    """`POST /v2/groups/{group_openid}/messages` 的成功响应。"""

    model_config = ConfigDict(extra="ignore")

    id: str = ""
    timestamp: str | int | None = None


@dataclass(frozen=True, slots=True)
class SendOutcome:
    """一次群消息发送的最终结果；失败不抛异常，由调用方看 ok。"""

    ok: bool
    message_id: str | None = None
    attempts: int = 0
    error: str | None = None


class QQWebhookEvent(BaseModel):
    """QQ 事件推送（webhook）的通用外壳。

    - `op == 0` 为事件分发，`t` 是事件类型（如 `GROUP_AT_MESSAGE_CREATE`）；
    - `op == 13` 为回调地址校验（需要 Ed25519 签名，见 docs/qq-bot.md）；
    - `d` 保持原始映射，具体字段由 `qq.events` 按事件类型解析。
    """

    model_config = ConfigDict(extra="allow")

    op: int = 0
    t: str = ""
    id: str = ""
    d: dict[str, Any] | None = None


class QQStatusView(BaseModel):
    """`GET /api/qq/status` 的响应；不暴露 AppSecret/AppID 明文。"""

    configured: bool
    api_base: str
    group_configured: bool
    admin_count: int
    commands_ready: bool
    ws_enabled: bool
    # WebSocket 连接观测（未启用 WS 时保持默认值）
    ws_connected: bool = False
    last_ws_event_at: str | None = None
    last_ws_error: str | None = None


class QQEventResponse(BaseModel):
    """webhook 处理结果（HTTP 200 时业务层结果）。"""

    ok: bool = True
    handled: bool = False
    replied: bool = False
    reason: str | None = Field(default=None)
