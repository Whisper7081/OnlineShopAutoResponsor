"""入站 worker 测试：分发、故障隔离、优雅停止。"""

from __future__ import annotations

import asyncio
from collections.abc import Callable

from core.audit import InMemoryAuditLog
from pipeline import OutcomeStatus, PipelineOutcome
from worker import InboundWorker
from xianyu.mock import MockXianyuChannel
from xianyu.protocol import InboundMessage


class StubAgent:
    """只关心 worker 行为，不跑真实管线。"""

    def __init__(self, fail_on: set[str] | None = None) -> None:
        self.handled: list[str] = []
        self.fail_on = fail_on or set()

    async def handle(self, inbound: InboundMessage) -> PipelineOutcome:
        if inbound.msg_id in self.fail_on:
            raise RuntimeError(f"故意失败: {inbound.msg_id}")
        self.handled.append(inbound.msg_id)
        return PipelineOutcome(OutcomeStatus.REPLIED, reply="ok")


def inbound(msg_id: str) -> InboundMessage:
    return InboundMessage(msg_id=msg_id, buyer_id="buyer-1", buyer_nick="买家", text="在吗")


async def wait_until(predicate: Callable[[], bool], *, limit_seconds: float = 2.0) -> None:
    deadline = asyncio.get_running_loop().time() + limit_seconds
    while asyncio.get_running_loop().time() < deadline:
        if predicate():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("等待条件超时")


async def test_worker_dispatches_in_order() -> None:
    channel = MockXianyuChannel()
    await channel.connect()
    audit = InMemoryAuditLog()
    agent = StubAgent()
    worker = InboundWorker(channel=channel, agent=agent, audit=audit)  # type: ignore[arg-type]
    task = worker.start()

    for msg_id in ("m-1", "m-2", "m-3"):
        channel.push_inbound(inbound(msg_id))

    await wait_until(lambda: len(agent.handled) == 3)
    await channel.close()
    await InboundWorker.stop(task)

    assert agent.handled == ["m-1", "m-2", "m-3"]
    assert "worker.error" not in audit.events()


async def test_worker_survives_handler_failure() -> None:
    channel = MockXianyuChannel()
    await channel.connect()
    audit = InMemoryAuditLog()
    agent = StubAgent(fail_on={"m-bad"})
    worker = InboundWorker(channel=channel, agent=agent, audit=audit)  # type: ignore[arg-type]
    task = worker.start()

    channel.push_inbound(inbound("m-good-1"))
    channel.push_inbound(inbound("m-bad"))
    channel.push_inbound(inbound("m-good-2"))

    def done() -> bool:
        errors = [entry for entry in audit.entries if entry.event == "worker.error"]
        return len(agent.handled) == 2 and len(errors) == 1

    await wait_until(done)
    await channel.close()
    await InboundWorker.stop(task)

    assert agent.handled == ["m-good-1", "m-good-2"]
    errors = [entry for entry in audit.entries if entry.event == "worker.error"]
    assert errors[0].msg_id == "m-bad"
    assert "RuntimeError" in errors[0].summary


async def test_worker_stops_when_channel_closes() -> None:
    channel = MockXianyuChannel()
    await channel.connect()
    audit = InMemoryAuditLog()
    worker = InboundWorker(channel=channel, agent=StubAgent(), audit=audit)  # type: ignore[arg-type]
    task = worker.start()

    await channel.close()

    await asyncio.wait_for(task, timeout=1.0)
    assert task.done()


async def test_stop_is_safe_for_already_finished_task() -> None:
    task = asyncio.create_task(asyncio.sleep(0))
    await task

    await InboundWorker.stop(task)  # 已结束的任务不应抛错
    assert task.result() is None


class ConcurrencyAgent:
    """记录每条消息的并发与起止顺序，用于验证有界并发与同买家保序。"""

    def __init__(self, *, gate: asyncio.Event | None = None) -> None:
        self.active = 0
        self.max_active = 0
        self.started: list[str] = []
        self.finished: list[str] = []
        self.gate = gate

    async def handle(self, inbound: InboundMessage) -> PipelineOutcome:
        self.active += 1
        self.max_active = max(self.max_active, self.active)
        self.started.append(inbound.msg_id)
        try:
            if self.gate is not None and inbound.buyer_id == "slow-buyer":
                await self.gate.wait()
            await asyncio.sleep(0.01)
            self.finished.append(inbound.msg_id)
            return PipelineOutcome(OutcomeStatus.REPLIED, reply="ok")
        finally:
            self.active -= 1


async def test_worker_allows_bounded_cross_buyer_concurrency() -> None:
    channel = MockXianyuChannel()
    await channel.connect()
    audit = InMemoryAuditLog()
    gate = asyncio.Event()
    agent = ConcurrencyAgent(gate=gate)
    worker = InboundWorker(
        channel=channel, agent=agent, audit=audit, concurrency=2, capacity=16
    )  # type: ignore[arg-type]
    task = worker.start()

    channel.push_inbound(
        InboundMessage(msg_id="a-1", buyer_id="slow-buyer", buyer_nick="A", text="在吗")
    )
    channel.push_inbound(
        InboundMessage(msg_id="a-2", buyer_id="slow-buyer", buyer_nick="A", text="还在吗")
    )
    channel.push_inbound(
        InboundMessage(msg_id="b-1", buyer_id="fast-buyer", buyer_nick="B", text="在吗")
    )

    # A 的慢请求未结束时，B 在并发额度内完成；A 的同买家消息保持顺序且不并发。
    await wait_until(lambda: "b-1" in agent.finished)
    assert agent.started.index("a-1") < agent.started.index("b-1")
    assert "a-2" not in agent.started
    assert agent.max_active <= 2

    gate.set()
    await wait_until(lambda: len(agent.finished) == 3)
    await channel.close()
    await InboundWorker.stop(task)
    assert agent.finished.index("a-1") < agent.finished.index("a-2")
    assert agent.max_active <= 2


async def test_worker_cancels_and_reclaims_inflight_tasks() -> None:
    channel = MockXianyuChannel()
    await channel.connect()
    audit = InMemoryAuditLog()
    started = asyncio.Event()
    cancelled = asyncio.Event()

    class _SlowAgent:
        async def handle(self, inbound: InboundMessage) -> PipelineOutcome:
            started.set()
            try:
                await asyncio.sleep(30)
            except asyncio.CancelledError:
                cancelled.set()
                raise
            return PipelineOutcome(OutcomeStatus.REPLIED, reply="ok")

    worker = InboundWorker(channel=channel, agent=_SlowAgent(), audit=audit)  # type: ignore[arg-type]
    task = worker.start()
    channel.push_inbound(inbound("slow-1"))
    await asyncio.wait_for(started.wait(), timeout=2.0)
    await InboundWorker.stop(task)
    assert cancelled.is_set()
    assert task.done()
    await channel.close()
