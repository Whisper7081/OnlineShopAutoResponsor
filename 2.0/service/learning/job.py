"""每日总结定时任务（不引入调度依赖，用 asyncio 睡到下一个触发点）。

- `DAILY_SUMMARY_AT=23:30`：本地时间，格式 `HH:MM`；
- 单进程部署使用；如果以后多 worker，需要改成外部调度或加分布式锁；
- 任何异常只记审计 `learning.failed`，不退出循环（第二天继续）。
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Callable
from datetime import datetime, timedelta

from core.audit import AuditEntry, AuditSink
from learning.summarizer import DailySummarizer

logger = logging.getLogger(__name__)

#: 默认每日总结时间（本地时间）。
DEFAULT_SUMMARY_AT = "23:30"


def parse_hhmm(value: str) -> tuple[int, int]:
    """解析 `HH:MM`；非法时回退默认 23:30，避免服务起不来。"""
    try:
        hour_text, minute_text = value.strip().split(":", 1)
        hour, minute = int(hour_text), int(minute_text)
    except (ValueError, AttributeError):
        return 23, 30
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return 23, 30
    return hour, minute


def seconds_until(at: str, now: datetime | None = None) -> float:
    """距离下一个 `at` 时刻的秒数（已经过了就排到明天）。"""
    current = now or datetime.now()
    hour, minute = parse_hhmm(at)
    target = current.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if target <= current:
        target += timedelta(days=1)
    return max((target - current).total_seconds(), 1.0)


class DailySummaryJob:
    def __init__(
        self,
        *,
        summarizer: DailySummarizer,
        audit: AuditSink,
        at: str = DEFAULT_SUMMARY_AT,
        clock: Callable[[], datetime] = datetime.now,
    ) -> None:
        self._summarizer = summarizer
        self._audit = audit
        self._at = at
        self._clock = clock
        self._task: asyncio.Task[None] | None = None

    def start(self) -> asyncio.Task[None]:
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._run_forever(), name="daily-summary")
        return self._task

    async def stop(self) -> None:
        task = self._task
        self._task = None
        if task is None:
            return
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task

    async def _run_forever(self) -> None:
        while True:
            delay = seconds_until(self._at, self._clock())
            await asyncio.sleep(delay)
            try:
                summary = await self._summarizer.run()
                logger.info(
                    "每日总结完成 date=%s playbook_added=%s",
                    summary.date,
                    summary.playbook_added,
                )
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # 单日失败不影响后续，落审计后继续
                self._audit.write(
                    AuditEntry(
                        event="learning.failed",
                        actor="learning",
                        target=self._at,
                        summary=f"{type(exc).__name__}: {exc}"[:120],
                        result="error",
                    )
                )
                logger.warning("每日总结失败：%s", exc)
