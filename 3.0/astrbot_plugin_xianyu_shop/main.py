"""插件入口。AstrBot 管理平台的生命周期、事件和消息上下文。"""

from __future__ import annotations

from astrbot.api.event import AstrMessageEvent, MessageChain, filter
from astrbot.api.star import Context, Star

from .service import CustomerService


class BuyerOnly(filter.CustomFilter):
    def filter(self, event, cfg):
        from .adapter import BuyerEvent

        return isinstance(event, BuyerEvent)


class OperatorOnly(filter.CustomFilter):
    def filter(self, event, cfg):
        if event.get_platform_name() == "xianyu_shop" or not event.is_admin():
            return False
        return event.get_message_str().strip().split(maxsplit=1)[:1] in (
            ["xy"],
            ["/xy"],
        )


class XianyuShop(Star):
    name = "astrbot_plugin_xianyu_shop"
    plugin_id = name

    def __init__(self, context: Context):
        super().__init__(context)
        from .adapter import XianyuPlatform

        self.platform_class = XianyuPlatform
        self.service = CustomerService(self)

    @filter.custom_filter(BuyerOnly, priority=10000)
    async def on_buyer(self, event: AstrMessageEvent):
        event.stop_event()
        await self.service.process(event)

    @filter.custom_filter(OperatorOnly, priority=10000)
    async def on_operator(self, event: AstrMessageEvent):
        event.stop_event()
        shops = [
            shop
            for shop in self.context.platform_manager.platform_insts
            if isinstance(shop, self.platform_class)
            and shop.active
            and shop.operator == event.unified_msg_origin
        ]
        if not shops or not event.is_admin() or event.get_platform_name() == "xianyu_shop":
            return
        try:
            response = await self.service.command(shops, event.get_message_str())
        except Exception as exc:
            self.logger.warning("闲鱼运营操作未完成 (%s)", type(exc).__name__)
            response = "操作未确认，请核对会话与平台记录，避免重复发送。"
        await event.send(MessageChain().message(response))

    async def terminate(self):
        for shop in list(self.context.platform_manager.platform_insts):
            if isinstance(shop, self.platform_class):
                await shop.terminate()
