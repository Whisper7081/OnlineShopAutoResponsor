"""闲鱼通道适配层：对外契约。

硬性约束（见 AGENTS.md）：
- Agent 逻辑只依赖本文件的协议，禁止直接调用 pyxianyu；
- 商品信息只能经 `get_item_info()` 获取，禁止编造商品属性。
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Protocol

CUSTOMIZATION_KEYWORDS: tuple[str, ...] = ("定制", "定做", "订做")


def _now() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True, slots=True)
class ItemInfo:
    """商品详情快照；字段缺省表示详情中未提供，禁止猜测补全。"""

    item_id: str
    title: str = ""
    description: str = ""
    price: str = ""
    condition: str = ""
    attributes: dict[str, str] = field(default_factory=dict)
    image_urls: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class InboundMessage:
    """一条买家入站消息。msg_id 是幂等键。"""

    msg_id: str
    buyer_id: str
    buyer_nick: str
    text: str
    item_id: str | None = None
    image_urls: tuple[str, ...] = ()
    has_attachment: bool = False
    received_at: datetime = field(default_factory=_now)

    @property
    def has_customization_keyword(self) -> bool:
        """文本是否显式提及“定制”关键词。"""
        return any(keyword in self.text for keyword in CUSTOMIZATION_KEYWORDS)

    @property
    def wants_customization(self) -> bool:
        """发送图片（或其它附件）或提及“定制”即视为定制意图。"""
        if self.image_urls or self.has_attachment:
            return True
        return self.has_customization_keyword


class MessageKind(StrEnum):
    TEXT = "text"
    IMAGE = "image"


class XianyuChannel(Protocol):
    """通道协议：新增真实实现时只改这一层，不动 Agent 逻辑。"""

    async def connect(self) -> None: ...

    async def close(self) -> None: ...

    def inbound(self) -> AsyncIterator[InboundMessage]:
        """持续产出买家入站消息；通道关闭后迭代自然结束。"""
        ...

    async def list_seller_items(self) -> list[ItemInfo]: ...

    async def get_item_info(self, item_id: str) -> ItemInfo | None:
        """商品详情；返回 None 表示通道拿不到，调用方不得自行编造。"""
        ...

    async def send_reply(self, in_reply_to: InboundMessage, text: str) -> str:
        """发送回复，返回通道侧消息 id。"""
        ...

    async def send_to(self, buyer_id: str, text: str) -> str:
        """按 buyer_id 主动发消息（QQ 群人工接管代发用），返回通道侧消息 id。

        实现方在拿不到该买家的会话记录时必须抛错，禁止猜测会话。
        """
        ...

    async def send_image_to(
        self, buyer_id: str, image_url: str, *, width: int = 0, height: int = 0
    ) -> str:
        """按 buyer_id 发一张图片（copysend 转发群图片用），返回通道侧消息 id。

        `image_url` 必须是平台可直接拉取的公网地址；实现方拿不到会话时必须抛错。
        """
        ...
