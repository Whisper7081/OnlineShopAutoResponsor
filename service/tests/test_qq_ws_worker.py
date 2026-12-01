"""WebSocket worker 测试：事件过滤、非目标群忽略、单条失败不中断。"""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from typing import Any

from core.audit import InMemoryAuditLog
from qq.dispatcher import CommandDispatcher, CommandOutcome
from qq.events import QQCommandEvent
from qq.gateway import GatewayEvent
from qq.notify import QQGroupNotifier
from qq.runtime import QQRuntime
from qq.ws_worker import QQWebSocketWorker
from session.machine import SessionMachine
from session.models import SessionState
from tests.fakes import RecordingQQBotClient

GROUP = "g1"
ADMIN = "a1"


class FakeGateway:
    def __init__(self, events: Sequence[GatewayEvent]) -> None:
        self._events = list(events)
        self.stopped = False

    async def events(self) -> AsyncIterator[GatewayEvent]:
        for event in self._events:
            yield event

    def stop(self) -> None:
        self.stopped = True


class FlakyDispatcher:
    """第一次调用抛异常，之后透传给真正的 dispatcher。"""

    def __init__(self, inner: CommandDispatcher) -> None:
        self._inner = inner
        self.calls = 0

    async def handle(self, event: QQCommandEvent) -> CommandOutcome:
        self.calls += 1
        if self.calls == 1:
            raise RuntimeError("dispatch boom")
        return await self._inner.handle(event)


def group_event(
    text: str,
    *,
    event_id: str = "e1",
    group: str = GROUP,
    member: str = ADMIN,
    event_type: str = "GROUP_AT_MESSAGE_CREATE",
) -> GatewayEvent:
    return GatewayEvent(
        op=0,
        event_type=event_type,
        event_id=event_id,
        data={
            "id": event_id,
            "content": text,
            "group_openid": group,
            "author": {"member_openid": member, "id": member},
        },
    )


def make_runtime(
    machine: SessionMachine,
    audit: InMemoryAuditLog,
    *,
    client: RecordingQQBotClient | None = None,
    dispatcher: Any = None,
) -> tuple[QQRuntime, RecordingQQBotClient]:
    bot_client = client or RecordingQQBotClient()
    notifier = QQGroupNotifier(client=bot_client, group_openid=GROUP, audit=audit)
    real_dispatcher = dispatcher or CommandDispatcher(
        machine=machine,
        admin_ids=frozenset({ADMIN}),
        audit=audit,
        notifier=notifier,
    )
    runtime = QQRuntime(
        client=bot_client,
        notifier=notifier,
        dispatcher=real_dispatcher,
        group_openid=GROUP,
        token_manager=None,  # type: ignore[arg-type]  # 测试不涉及 token
    )
    return runtime, bot_client


async def test_worker_handles_group_command(
    machine: SessionMachine, audit: InMemoryAuditLog
) -> None:
    runtime, client = make_runtime(machine, audit)
    worker = QQWebSocketWorker(
        gateway=FakeGateway([group_event("/pause buyer-ws")]),  # type: ignore[arg-type]
        runtime=runtime,
        audit=audit,
    )

    await worker.run()

    assert (await machine.get("buyer-ws")).state is SessionState.PAUSED
    assert any("已暂停" in text for text in client.sent_texts)


async def test_worker_skips_non_message_events(
    machine: SessionMachine, audit: InMemoryAuditLog
) -> None:
    runtime, client = make_runtime(machine, audit)
    worker = QQWebSocketWorker(
        gateway=FakeGateway(
            [
                GatewayEvent(op=0, event_type="READY", event_id="r1", data={"session_id": "s"}),
                group_event("", event_type="GROUP_ADD_ROBOT"),
                group_event("/status buyer-ws", event_id="e2"),
            ]
        ),  # type: ignore[arg-type]
        runtime=runtime,
        audit=audit,
    )

    await worker.run()

    assert "qq.event.ignored" not in audit.events()  # 非消息事件在 worker 层就被过滤
    assert "qq.command" in audit.events()
    assert len(client.sent_texts) == 1


async def test_worker_ignores_other_group(
    machine: SessionMachine, audit: InMemoryAuditLog
) -> None:
    runtime, client = make_runtime(machine, audit)
    worker = QQWebSocketWorker(
        gateway=FakeGateway([group_event("/pause buyer-ws", group="other-group")]),  # type: ignore[arg-type]
        runtime=runtime,
        audit=audit,
    )

    await worker.run()

    assert (await machine.get("buyer-ws")).state is SessionState.AUTO
    assert client.sent_texts == []
    assert "qq.event.ignored" in audit.events()


async def test_worker_survives_single_event_error(
    machine: SessionMachine, audit: InMemoryAuditLog
) -> None:
    real = CommandDispatcher(
        machine=machine,
        admin_ids=frozenset({ADMIN}),
        audit=audit,
    )
    runtime, client = make_runtime(machine, audit, dispatcher=FlakyDispatcher(real))
    worker = QQWebSocketWorker(
        gateway=FakeGateway(
            [
                group_event("/pause buyer-ws", event_id="bad"),
                group_event("/pause buyer-ws", event_id="good"),
            ]
        ),  # type: ignore[arg-type]
        runtime=runtime,
        audit=audit,
    )

    await worker.run()

    assert "qq.ws.event_error" in audit.events()
    assert (await machine.get("buyer-ws")).state is SessionState.PAUSED
    assert any("已暂停" in text for text in client.sent_texts)


async def test_stop_marks_gateway_stopped(machine: SessionMachine, audit: InMemoryAuditLog) -> None:
    runtime, _ = make_runtime(machine, audit)
    gateway = FakeGateway([])
    worker = QQWebSocketWorker(gateway=gateway, runtime=runtime, audit=audit)  # type: ignore[arg-type]

    worker.stop()

    assert gateway.stopped is True
