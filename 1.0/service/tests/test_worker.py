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


async def wait_until(
    predicate: Callable[[], bool], *, limit_seconds: float = 2.0
) -> None:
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
