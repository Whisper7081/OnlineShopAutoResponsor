"""回复汇报聚合：把窗口内的多条回复合并成一条 QQ 群消息，避免占用主动消息额度。"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from contextlib import suppress

from core.notify import ReplyBatchReporter, ReplyReportBatch, ReplyReportNotice


class ReplyReportAggregator:
    """实现 `ReplyReporter` 的合并层；窗口结束或进程退出时统一发送。"""

    def __init__(
        self,
        *,
        inner: ReplyBatchReporter,
        window_seconds: float = 60.0,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._inner = inner
        self._window = max(window_seconds, 1.0)
        self._sleep = sleep
        self._buffer: list[ReplyReportNotice] = []
        self._lock = asyncio.Lock()
        self._task: asyncio.Task[None] | None = None

    async def send_reply_report(self, notice: ReplyReportNotice) -> bool:
        async with self._lock:
            self._buffer.append(notice)
            if self._task is None:
                self._task = asyncio.create_task(self._run())
        return True

    async def flush(self) -> bool:
        async with self._lock:
            if not self._buffer:
                return True
            batch = ReplyReportBatch(tuple(self._buffer))
            self._buffer.clear()
        try:
            return await self._inner.send_reply_batch(batch)
        except Exception:
            return False

    async def aclose(self) -> None:
        task = self._task
        self._task = None
        if task is not None and not task.done():
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
        await self.flush()

    async def _run(self) -> None:
        while True:
            await self._sleep(self._window)
            await self.flush()
            async with self._lock:
                if not self._buffer:
                    self._task = None
                    return
