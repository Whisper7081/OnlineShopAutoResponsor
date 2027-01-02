"""基于 UMO 的通用定时 / 主动任务调度器。

仅依赖 `core/` 协议，严禁依赖 `agent/`。
所有主动出站一律经 `AdapterManager.send_by_umo()` 执行，受白名单与启停门禁约束。
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from core.adapters import AdapterManager
from core.audit import AuditEntry, AuditSink
from core.outbound import OutboundGate, OutboundRequest, OutboundStatus

__all__ = [
    "JobRunner",
    "ScheduledJobSpec",
    "UmoScheduler",
]

JobRunner = Callable[[], Awaitable[str | None]]


def _now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


@dataclass(frozen=True, slots=True)
class ScheduledJobSpec:
    """定时任务定义。"""

    job_id: str
    name: str
    umo: str
    interval_seconds: float
    enabled: bool = True
    description: str = ""


@dataclass(slots=True)
class _JobState:
    spec: ScheduledJobSpec
    runner: JobRunner
    enabled: bool
    next_run_mono: float
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    run_count: int = 0
    last_run_at: str | None = None
    last_error: str | None = None


class UmoScheduler:
    """管理周期性主动任务的注册、热启停、防重入执行与优雅停止。"""

    def __init__(
        self,
        *,
        adapters: AdapterManager,
        audit: AuditSink | None = None,
        tick_seconds: float = 0.5,
        outbound_gate: OutboundGate | None = None,
    ) -> None:
        self._adapters = adapters
        self._audit = audit
        self._tick = max(0.05, tick_seconds)
        self._jobs: dict[str, _JobState] = {}
        self._task: asyncio.Task[None] | None = None
        self._stopped = False
        self._outbound = outbound_gate or OutboundGate(adapters=adapters, audit=audit)

    def register(self, spec: ScheduledJobSpec, runner: JobRunner) -> None:
        job_id = spec.job_id.strip()
        if not job_id:
            raise ValueError("job_id 不能为空")
        if job_id in self._jobs:
            raise ValueError(f"定时任务已存在: {job_id}")
        if spec.interval_seconds < 1.0:
            raise ValueError("interval_seconds 必须 >= 1.0")
        self._jobs[job_id] = _JobState(
            spec=spec,
            runner=runner,
            enabled=spec.enabled,
            next_run_mono=time.monotonic() + spec.interval_seconds,
        )

    def toggle(self, job_id: str, enabled: bool) -> dict[str, Any]:
        state = self._jobs.get(job_id)
        if state is None:
            raise KeyError(f"未注册的定时任务: {job_id}")
        state.enabled = enabled
        if enabled:
            state.next_run_mono = time.monotonic() + state.spec.interval_seconds
        if self._audit is not None:
            self._audit.write(
                AuditEntry(
                    event="scheduler.job.toggle",
                    actor="scheduler",
                    target=job_id,
                    summary=f"任务 {job_id} {'已启用' if enabled else '已停用'}",
                )
            )
        return self._to_dict(state)

    async def run_once(self, job_id: str) -> bool:
        """立即执行一次任务（带防重入锁）；返回是否成功完成。"""
        state = self._jobs.get(job_id)
        if state is None:
            raise KeyError(f"未注册的定时任务: {job_id}")
        if state.lock.locked():
            return False
        async with state.lock:
            state.last_run_at = _now_iso()
            state.next_run_mono = time.monotonic() + state.spec.interval_seconds
            try:
                text = await state.runner()
                if text and text.strip():
                    result = await self._outbound.send(
                        OutboundRequest(
                            umo=state.spec.umo,
                            text=text.strip(),
                            actor="scheduler",
                            event_id=f"{job_id}:{state.run_count}",
                            audience="operator",
                            require_guard=True,
                            require_auto_state=False,
                        )
                    )
                    if result.status is not OutboundStatus.SENT:
                        state.last_error = f"outbound_{result.status.value}:{result.reason}"[:160]
                        if self._audit is not None:
                            self._audit.write(
                                AuditEntry(
                                    event="scheduler.job.error",
                                    actor="scheduler",
                                    target=state.spec.umo,
                                    summary=f"任务 {job_id} 未发送: {result.reason}",
                                    result="error",
                                    extra={"job_id": job_id},
                                )
                            )
                        return False
                state.run_count += 1
                state.last_error = None
                if self._audit is not None:
                    self._audit.write(
                        AuditEntry(
                            event="scheduler.job.run",
                            actor="scheduler",
                            target=state.spec.umo,
                            summary=f"任务 {job_id} 执行完成",
                            extra={"job_id": job_id},
                        )
                    )
                return True
            except Exception as exc:
                state.last_error = f"{exc.__class__.__name__}: {exc}"[:160]
                if self._audit is not None:
                    self._audit.write(
                        AuditEntry(
                            event="scheduler.job.error",
                            actor="scheduler",
                            target=state.spec.umo,
                            summary=f"任务 {job_id} 失败: {exc.__class__.__name__}",
                            result="error",
                            extra={"job_id": job_id},
                        )
                    )
                return False

    def start(self) -> None:
        if self._task is not None and not self._task.done():
            return
        self._stopped = False
        self._task = asyncio.create_task(self._loop(), name="umo-scheduler")

    async def stop(self) -> None:
        self._stopped = True
        task = self._task
        self._task = None
        if task is None:
            return
        if not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

    async def _loop(self) -> None:
        while not self._stopped:
            now = time.monotonic()
            for job_id, state in list(self._jobs.items()):
                if state.enabled and now >= state.next_run_mono:
                    await self.run_once(job_id)
            await asyncio.sleep(self._tick)

    def list_jobs(self) -> list[dict[str, Any]]:
        return [self._to_dict(state) for state in self._jobs.values()]

    @staticmethod
    def _to_dict(state: _JobState) -> dict[str, Any]:
        return {
            "job_id": state.spec.job_id,
            "name": state.spec.name,
            "umo": state.spec.umo,
            "interval_seconds": state.spec.interval_seconds,
            "enabled": state.enabled,
            "description": state.spec.description,
            "run_count": state.run_count,
            "last_run_at": state.last_run_at,
            "last_error": state.last_error,
        }
