"""WebSocket 事件 worker：把网关事件接到业务处理，单条失败不拖垮连接。

与 `worker.py`（闲鱼入站）同一套约定：
- 只处理群消息类事件（`GROUP_AT_MESSAGE_CREATE` 等），其它事件（READY / 进群通知…）跳过；
- 单条事件处理失败写 `qq.ws.event_error` 审计后继续，绝不让异常冒到网关循环。
"""

from __future__ import annotations

import asyncio
import logging

from core.audit import AuditEntry, AuditSink
from core.unified_pipeline import UnifiedPipeline
from qq.events import GROUP_MESSAGE_EVENT_TYPES
from qq.gateway import QQGateway
from qq.ingest import handle_event
from qq.models import QQWebhookEvent
from qq.runtime import QQRuntime

logger = logging.getLogger(__name__)

ERROR_SUMMARY_LIMIT = 200


class QQWebSocketWorker:
    def __init__(
        self,
        *,
        gateway: QQGateway,
        runtime: QQRuntime,
        audit: AuditSink,
        pipeline: UnifiedPipeline | None = None,
    ) -> None:
        self._gateway = gateway
        self._runtime = runtime
        self._audit = audit
        self._pipeline = pipeline

    @property
    def gateway(self) -> QQGateway:
        return self._gateway

    async def run(self) -> None:
        async for event in self._gateway.events():
            if event.op != 0 or event.event_type not in GROUP_MESSAGE_EVENT_TYPES:
                continue
            payload = QQWebhookEvent(
                op=0,
                t=event.event_type,
                id=event.event_id,
                d=dict(event.data),
            )
            try:
                response = await handle_event(
                    runtime=self._runtime,
                    audit=self._audit,
                    payload=payload,
                    pipeline=self._pipeline,
                )
                logger.info(
                    "WebSocket 事件已处理 type=%s id=%s handled=%s reason=%s",
                    event.event_type,
                    event.event_id,
                    response.handled,
                    response.reason,
                )
            except Exception as exc:  # 单条失败必须记录并继续，不能让连接循环停摆
                summary = f"{type(exc).__name__}: {exc}"[:ERROR_SUMMARY_LIMIT]
                logger.exception("处理 WebSocket 事件失败 type=%s", event.event_type)
                self._audit.write(
                    AuditEntry(
                        event="qq.ws.event_error",
                        actor="qq.ws",
                        target=event.event_type,
                        msg_id=event.event_id,
                        summary=summary,
                        result="error",
                    )
                )

    def start(self) -> asyncio.Task[None]:
        return asyncio.create_task(self.run(), name="qq-websocket-worker")

    def stop(self) -> None:
        self._gateway.stop()

    @staticmethod
    async def stop_task(task: asyncio.Task[None]) -> None:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            return
