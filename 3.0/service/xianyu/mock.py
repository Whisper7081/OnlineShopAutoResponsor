"""假通道：本地开发与测试用，不触碰真实闲鱼。

实现 `XianyuChannel` 协议：记录所有外发回复，并可注入入站消息，
便于在没有真实账号的情况下验证整条管线与 worker。
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Mapping
from pathlib import Path

from xianyu.protocol import InboundMessage, ItemInfo


class MockXianyuChannel:
    def __init__(self, items: Mapping[str, ItemInfo] | None = None) -> None:
        self.items: dict[str, ItemInfo] = dict(items or {})
        self.sent: list[tuple[str, str]] = []
        self.sent_images: list[tuple[str, str]] = []
        self.connected = False
        self._next_id = 0
        self._queue: asyncio.Queue[InboundMessage | None] = asyncio.Queue()

    def register_item(self, item: ItemInfo) -> None:
        self.items[item.item_id] = item

    def push_inbound(self, inbound: InboundMessage) -> None:
        """把一条入站消息放进队列，供 worker 消费。"""
        self._queue.put_nowait(inbound)

    @property
    def sent_texts(self) -> list[str]:
        return [text for _, text in self.sent]

    async def connect(self) -> None:
        self.connected = True

    async def close(self) -> None:
        self.connected = False
        # 用哨兵唤醒可能阻塞中的 inbound()，让 worker 优雅退出
        self._queue.put_nowait(None)

    async def inbound(self) -> AsyncIterator[InboundMessage]:
        while True:
            item = await self._queue.get()
            if item is None:
                return
            yield item

    async def list_seller_items(self) -> list[ItemInfo]:
        return list(self.items.values())

    async def get_item_info(self, item_id: str) -> ItemInfo | None:
        return self.items.get(item_id)

    async def send_reply(self, in_reply_to: InboundMessage, text: str) -> str:
        if not self.connected:
            raise RuntimeError("mock 通道未连接，禁止发送")
        self._next_id += 1
        remote_id = f"mock-out-{self._next_id}"
        self.sent.append((in_reply_to.buyer_id, text))
        return remote_id

    async def send_to(self, buyer_id: str, text: str) -> str:
        """按 buyer_id 主动发送（QQ 群人工接管代发用），本地记录即可。"""
        if not self.connected:
            raise RuntimeError("mock 通道未连接，禁止发送")
        self._next_id += 1
        remote_id = f"mock-out-{self._next_id}"
        self.sent.append((buyer_id, text))
        return remote_id

    async def send_image_to(
        self, buyer_id: str, image_url: str, *, width: int = 0, height: int = 0
    ) -> str:
        """按 buyer_id 发图片（copysend / 商品发图端口）；本地记录 URL，不发网络。"""
        if not self.connected:
            raise RuntimeError("mock 通道未连接，禁止发送")
        self._next_id += 1
        remote_id = f"mock-img-{self._next_id}"
        self.sent_images.append((buyer_id, image_url))
        return remote_id

    async def send_local_image(
        self, buyer_id: str, image_path: Path, *, public_url: str = ""
    ) -> str:
        """发送本地商品图片端口（mock 通道记录发送路径或公网 URL，便于测试）。"""
        if not self.connected:
            raise RuntimeError("mock 通道未连接，禁止发送")
        self._next_id += 1
        remote_id = f"mock-local-img-{self._next_id}"
        self.sent_images.append((buyer_id, public_url or str(image_path)))
        return remote_id

    def reset(self) -> None:
        self.sent.clear()
        self.sent_images.clear()
        self._next_id = 0
