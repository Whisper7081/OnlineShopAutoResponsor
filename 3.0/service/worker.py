"""入站消息 worker：把通道消息流接到管线，保证单条消息失败不拖垮整个循环。"""

from __future__ import annotations

import asyncio
import logging
from collections import deque

from core.audit import AuditEntry, AuditSink
from items_kb import ItemKnowledgeStore
from pipeline import SupportAgent
from xianyu.protocol import InboundMessage, XianyuChannel

logger = logging.getLogger(__name__)

ERROR_SUMMARY_LIMIT = 200


class InboundWorker:
    def __init__(
        self,
        *,
        channel: XianyuChannel,
        agent: SupportAgent,
        audit: AuditSink,
        items: ItemKnowledgeStore | None = None,
        concurrency: int = 4,
        capacity: int = 128,
    ) -> None:
        self._channel = channel
        self._agent = agent
        self._audit = audit
        self._items = items
        self._concurrency = max(1, concurrency)
        self._capacity = max(1, capacity)

    async def run(self) -> None:
        slots = asyncio.Semaphore(self._concurrency)
        capacity = asyncio.Semaphore(self._capacity)
        queues: dict[str, deque[InboundMessage]] = {}
        tasks: set[asyncio.Task[None]] = set()

        async def consume(buyer_id: str) -> None:
            try:
                while queues[buyer_id]:
                    message = queues[buyer_id].popleft()
                    try:
                        async with slots:
                            await self._process(message)
                    finally:
                        capacity.release()
            finally:
                queues.pop(buyer_id, None)

        try:
            async for inbound in self._channel.inbound():
                await capacity.acquire()
                stage = getattr(self._agent, "stage_inbound", None)
                if callable(stage):
                    await stage(inbound)
                if inbound.buyer_id in queues:
                    queues[inbound.buyer_id].append(inbound)
                else:
                    queues[inbound.buyer_id] = deque([inbound])
                    task = asyncio.create_task(consume(inbound.buyer_id))
                    tasks.add(task)
                    task.add_done_callback(tasks.discard)
            if tasks:
                await asyncio.gather(*tasks)
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    async def _process(self, inbound: InboundMessage) -> None:
        await self._handle_one(inbound)
        # 普通回复已缓存详情。补齐暂停、定制等无需生成回复的分支。
        if inbound.item_id and self._items:
            try:
                if self._items.get_item(inbound.item_id) is None:
                    item = await self._channel.get_item_info(inbound.item_id)
                    if item:
                        self._items.upsert_snapshot(item)
            except Exception as exc:
                logger.warning("商品快照缓存失败：%s", type(exc).__name__)

    async def _handle_one(self, inbound: InboundMessage) -> None:
        try:
            outcome = await self._agent.handle(inbound)
            logger.info(
                "入站消息已处理 buyer=%s msg=%s status=%s",
                inbound.buyer_id,
                inbound.msg_id,
                outcome.status.value,
            )
        except Exception as exc:  # 单条失败必须记录并继续，不能让 worker 停摆
            summary = type(exc).__name__
            logger.error("处理入站消息失败 type=%s", summary)
            self._audit.write(
                AuditEntry(
                    event="worker.error",
                    actor="worker",
                    target=inbound.buyer_id,
                    msg_id=inbound.msg_id,
                    summary=summary,
                    result="error",
                )
            )

    def start(self) -> asyncio.Task[None]:
        return asyncio.create_task(self.run(), name="xianyu-inbound-worker")

    @staticmethod
    async def stop(task: asyncio.Task[None]) -> None:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            return
