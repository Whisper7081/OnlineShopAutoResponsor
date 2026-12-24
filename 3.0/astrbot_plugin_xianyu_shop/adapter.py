"""只负责认证、收件和路由，客服生成与持久化交给 AstrBot。"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
from collections import OrderedDict
from dataclasses import dataclass

from astrbot.api.message_components import Plain
from astrbot.api.platform import (
    AstrBotMessage,
    AstrMessageEvent,
    MessageMember,
    MessageType,
    Platform,
    PlatformMetadata,
    register_platform_adapter,
)

from .policy import redact
from .transport import Incoming, MockTransport, XianyuTransport

TYPE = "xianyu_shop"
DESCRIPTION = "闲鱼私聊客服"
DEFAULTS = {
    "id": TYPE,
    "type": TYPE,
    "enable": False,
    "mode": "mock",
    "cookie_env": "XIANYU_COOKIE",
    "operator_umo": "",
    "provider_id": "",
    "timeout_seconds": 45,
    "notify_every_message": False,
}
FIELDS = {
    "mode": {"type": "string", "description": "通道", "options": ["mock", "live"]},
    "cookie_env": {
        "type": "string",
        "description": "存放闲鱼 Cookie 的环境变量名，禁止填写凭据本身",
    },
    "operator_umo": {
        "type": "string",
        "description": "AstrBot 运营会话 UMO，真实通道必填",
    },
    "provider_id": {
        "type": "string",
        "description": "模型提供商 ID，留空跟随 AstrBot 当前模型",
    },
    "timeout_seconds": {
        "type": "int",
        "description": "模型与商品查询超时秒数（5 到 120）",
    },
    "notify_every_message": {
        "type": "bool",
        "description": "向运营会话汇报每条咨询的脱敏摘要",
    },
}


def key_for(*parts: str) -> str:
    raw = json.dumps(parts, ensure_ascii=False, separators=(",", ":")).encode()
    return hashlib.sha256(raw).hexdigest()[:32]


@dataclass(frozen=True, repr=False)
class Route:
    conversation_id: str
    buyer_id: str
    item_id: str
    ticket: str
    session_id: str


class BuyerEvent(AstrMessageEvent):
    """普通插件及通用出错提示不得绕过人工接管、商品规则或发送锁。"""

    def __init__(self, platform: XianyuPlatform, route: Route, msg: Incoming):
        self.shop = platform
        self.route = route
        self.has_images = bool(msg.images) or msg.text.strip() in {"[图片]", "[图片消息]"}
        self.question = redact(msg.text.strip()) or ("[图片]" if msg.images else "")
        message = AstrBotMessage()
        message.type = MessageType.FRIEND_MESSAGE
        message.session_id = route.session_id
        message.self_id = platform.client_self_id
        message.message_id = key_for(route.ticket, msg.msg_id)
        message.sender = MessageMember(user_id="buyer_" + route.ticket, nickname="闲鱼买家")
        # 买家发来的斜杠命令与宿主命令隔离。原始 Cookie、昵称、图片链接均不入队。
        message.message_str = "【闲鱼咨询】" + self.question
        message.message = [Plain(message.message_str)]
        message.raw_message = {"has_images": self.has_images}
        super().__init__(message.message_str, message, platform.meta(), route.session_id)
        self.is_wake = True
        self.is_at_or_wake_command = False
        self.should_call_llm(True)
        self.set_extra("_api_key_allow_admin_role", False)
        self.set_extra("enable_streaming", False)

    async def send(self, message_chain):
        # AstrBot 的系统提醒（限流、权限、异常）不应成为面向买家的回复。
        return None


@register_platform_adapter(
    TYPE,
    DESCRIPTION,
    default_config_tmpl=DEFAULTS.copy(),
    adapter_display_name="闲鱼店铺",
    support_streaming_message=False,
    config_metadata=FIELDS,
)
class XianyuPlatform(Platform):
    def __init__(self, platform_config, platform_settings, event_queue):
        cfg = {**DEFAULTS, **platform_config}
        super().__init__(cfg, event_queue)
        self.instance = str(cfg["id"]).strip()
        if not self.instance or ":" in self.instance:
            raise ValueError("闲鱼平台实例 ID 为空或含冒号")
        self.operator = str(cfg["operator_umo"]).strip()
        if self.operator and not re.fullmatch(
            r"[^:]+:(FriendMessage|GroupMessage):.+", self.operator
        ):
            raise ValueError("请填写有效的运营 UMO")
        if self.operator.split(":", 1)[0] == self.instance:
            raise ValueError("运营通知不能发送到买家通道")
        self.provider_id = str(cfg["provider_id"]).strip()
        self.timeout = min(120, max(5, int(cfg["timeout_seconds"])))
        self.live = cfg["mode"] == "live"
        if self.live:
            if not self.operator:
                raise ValueError("请先配置有人工值守的运营会话")
            env = str(cfg["cookie_env"])
            if not re.fullmatch(r"XIANYU_[A-Z0-9_]*COOKIE[A-Z0-9_]*", env):
                raise ValueError("请使用 XIANYU_COOKIE 或店铺专属的环境变量名")
            cookie = os.getenv(env, "").strip()
            seller = re.search(r"(?:^|;\s*)unb=([0-9]+)(?:;|$)", cookie)
            if not seller:
                raise ValueError("未配置有效闲鱼登录态")
            self.account = key_for(self.instance, "live", seller[1])
            self.transport = XianyuTransport(cookie)
        elif cfg["mode"] == "mock":
            self.account = key_for(self.instance, "mock")
            self.transport = MockTransport()
        else:
            raise ValueError("通道须为 mock 或 live")
        self.routes: OrderedDict[str, Route] = OrderedDict()
        self.recent: OrderedDict[str, Route] = OrderedDict()
        self.active = False

    def meta(self):
        return PlatformMetadata(
            name=TYPE,
            description=DESCRIPTION,
            id=self.instance,
            support_streaming_message=False,
            support_proactive_message=False,
        )

    def convert(self, msg: Incoming) -> BuyerEvent | None:
        if not (
            msg.buyer_id and msg.conversation_id and msg.msg_id and (msg.text.strip() or msg.images)
        ):
            return None
        ticket = key_for(self.account, msg.buyer_id, msg.conversation_id)[:16]
        # 仍交给持久化去重判断，旧商品的重投不能覆盖最新回信目标。
        message_id = key_for(ticket, msg.msg_id)
        if message_id in self.recent:
            return BuyerEvent(self, self.recent[message_id], msg)
        prior = self.routes.get(ticket)
        item = msg.item_id or (prior.item_id if prior else "")
        route = Route(msg.conversation_id, msg.buyer_id, item, ticket, key_for(ticket, item))
        self.routes[ticket] = route
        self.routes.move_to_end(ticket)
        self.recent[message_id] = route
        if len(self.recent) > 4096:
            self.recent.popitem(last=False)
        if len(self.routes) > 4096:
            self.routes.popitem(last=False)
        return BuyerEvent(self, route, msg)

    async def run(self):
        try:
            await self.transport.connect()
            self.active = True
            async for incoming in self.transport.inbound():
                if not self.active:
                    break
                event = self.convert(incoming)
                if event is not None:
                    try:
                        self.commit_event(event)
                    except asyncio.QueueFull:
                        await self._event_queue.put(event)
        finally:
            await self.terminate()

    async def terminate(self):
        self.active = False
        self.routes.clear()
        self.recent.clear()
        await self.transport.close()

    async def send_by_session(self, session, message_chain):
        raise PermissionError("请从已授权的运营会话使用 /xy reply 人工回复")
