"""真实通道的后台同步与手动同步共用同一任务，切换账号前统一取消。"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from core.audit import AuditEntry, AuditSink
from items_kb import ItemKnowledgeError, ItemKnowledgeStore
from learning.recorder import LearningRecorder
from learning.store import LearningStore
from session.machine import SessionMachine
from session.models import ChatMessage, ChatRole
from xianyu.live import HistoryRequestError, HistoryTimeout
from xianyu.pyxianyu_channel import HistoryPageError, PyxianyuChannel, PyxianyuChannelError

Kind = Literal["items", "conversations"]


@dataclass(slots=True)
class SyncProgress:
    state: Literal["waiting", "running", "ok", "partial", "error"] = "waiting"
    count: int = 0
    failed: int = 0
    detail: str = ""
    finished_at: str | None = None


class XianyuSync:
    def __init__(
        self,
        channel: PyxianyuChannel,
        items: ItemKnowledgeStore,
        machine: SessionMachine,
        learning: LearningStore,
        audit: AuditSink,
    ) -> None:
        self.channel = channel
        self.items = items
        self.machine = machine
        self.learning = learning
        self.recorder = LearningRecorder(learning)
        self.audit = audit
        self.progress: dict[Kind, SyncProgress] = {}
        self.tasks: dict[Kind, asyncio.Task[SyncProgress]] = {}
        self.bootstrap: asyncio.Task[None] | None = None

    def start(self) -> None:
        if self.channel.configured:
            self.progress["conversations"] = SyncProgress()
            self.bootstrap = asyncio.create_task(self._initial())

    async def _initial(self) -> None:
        async def history_when_ready() -> None:
            await self.channel.wait_ready()
            await self.run("conversations")

        await asyncio.gather(self.run("items"), history_when_ready(), return_exceptions=True)

    async def stop(self) -> None:
        tasks: list[asyncio.Task[object]] = [*self.tasks.values()]
        if self.bootstrap:
            tasks.append(self.bootstrap)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self.tasks.clear()
        self.progress.clear()
        self.bootstrap = None

    async def run(self, kind: Kind) -> SyncProgress:
        task = self.tasks.get(kind)
        if task is None or task.done():
            progress = SyncProgress(state="running")
            self.progress[kind] = progress
            task = asyncio.create_task(self._run(kind, progress))
            self.tasks[kind] = task
        return await asyncio.shield(task)

    async def _run(self, kind: Kind, progress: SyncProgress) -> SyncProgress:
        first_failure: Exception | None = None

        def failed(exc: Exception) -> None:
            nonlocal first_failure
            if first_failure is None:
                first_failure = exc
            progress.failed += 1

        completed = 0
        stage = "商品列表" if kind == "items" else "会话列表"
        reason = "本地处理失败"
        try:
            async with asyncio.timeout(120):
                if kind == "items":
                    async for item in self.channel.iter_seller_items():
                        stage = "商品写入"
                        try:
                            self.items.upsert_snapshot(item)
                            progress.count += 1
                            completed += 1
                        except ItemKnowledgeError as exc:
                            failed(exc)
                        stage = "商品详情"
                else:
                    async for batch in self.channel.recent_history(on_page_error=failed):
                        if not batch:
                            continue
                        stage = "历史写入"
                        first = batch[0].message
                        buyer = first.buyer_id
                        messages = [
                            ChatMessage(
                                role=ChatRole.HUMAN if record.from_seller else ChatRole.BUYER,
                                text=record.message.text,
                                msg_id=record.message.msg_id,
                                ts=record.message.received_at.isoformat(),
                                image_urls=record.message.image_urls,
                                item_id=record.message.item_id,
                            )
                            for record in batch
                        ]
                        progress.count += await self.machine.import_history(
                            buyer, first.buyer_nick, messages
                        )
                        # 先登记会话去重 ID，再核对档案，防止实时推送与回填重复记账。
                        known = {m.msg_id for m in self.learning.read_chat(buyer, limit=0)}
                        for record, message in zip(batch, messages, strict=True):
                            msg = record.message
                            if msg.msg_id in known:
                                continue
                            self.recorder.record(
                                buyer_id=buyer,
                                buyer_nick=msg.buyer_nick,
                                role=message.role.value,
                                text=msg.text,
                                kind="history",
                                item_id=msg.item_id,
                                msg_id=msg.msg_id,
                                image_urls=msg.image_urls,
                                recorded_at=msg.received_at,
                            )
                            known.add(msg.msg_id)
                        completed += 1
                        stage = "历史消息"
            if first_failure is not None:
                stage = "商品写入" if kind == "items" else "历史消息"
                if not completed:
                    raise first_failure
                progress.state = "partial"
                unit = "件商品" if kind == "items" else "个会话"
                progress.detail = f"{progress.failed} {unit}未同步，请重试"
            else:
                progress.state = "ok"
            return progress
        except HistoryRequestError as exc:
            stage = exc.stage
            reason = f"平台返回 {exc.code}" if exc.code else "平台拒绝请求"
            raise
        except TimeoutError as exc:
            if isinstance(exc, HistoryTimeout):
                stage = exc.stage
            reason = "请求超时"
            raise
        except ConnectionError:
            reason = "连接中断"
            raise
        except PyxianyuChannelError as exc:
            reason = "响应格式无法识别"
            if isinstance(exc, HistoryPageError):
                stage = "历史消息"
            raise
        except asyncio.CancelledError:
            reason = "任务取消"
            raise
        finally:
            if progress.state == "running":
                progress.state = "error"
                progress.detail = f"{stage}：{reason}"
            progress.finished_at = datetime.now(UTC).isoformat(timespec="seconds")
            summary = f"同步 {progress.count} 条"
            if progress.detail:
                summary += f"（{progress.detail}）"
            self.audit.write(
                AuditEntry(
                    event=f"xianyu.sync.{kind}",
                    actor="system",
                    target="xianyu",
                    summary=summary,
                    result=progress.state,
                )
            )
