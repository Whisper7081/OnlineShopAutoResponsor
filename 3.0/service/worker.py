"""入站消息 worker：把通道消息流接到管线，保证单条消息失败不拖垮整个循环。"""

from __future__ import annotations

import asyncio
import logging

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
    ) -> None:
        self._channel = channel
        self._agent = agent
        self._audit = audit
        self._items = items

    async def run(self) -> None:
        async for inbound in self._channel.inbound():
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
            summary = f"{type(exc).__name__}: {exc}"[:ERROR_SUMMARY_LIMIT]
            logger.exception("处理入站消息失败 buyer=%s msg=%s", inbound.buyer_id, inbound.msg_id)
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
