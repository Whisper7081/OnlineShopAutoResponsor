"""统一出站策略回归：授权、状态门禁、护栏、幂等、结果未知与人工代发。"""

from __future__ import annotations

import pytest

from agent.guard import check_reply
from core.adapters import AdapterHealth, AdapterManager, ConfigFieldSchema
from core.audit import InMemoryAuditLog
from core.channel import QQ_PROFILE
from core.dispatcher import CommandDispatcher
from core.outbound import OutboundGate, OutboundRequest, OutboundStatus
from core.scheduler import ScheduledJobSpec, UmoScheduler
from session.machine import SessionMachine
from session.store import InMemorySessionStore
from xianyu.mock import MockXianyuChannel


class _Adapter:
    def __init__(self, instance_id: str, channel: str, *, fail: bool = False) -> None:
        self._instance_id = instance_id
        self._channel = channel
        self.fail = fail
        self.sent: list[tuple[str, str, str]] = []

    @property
    def instance_id(self) -> str:
        return self._instance_id

    @property
    def channel(self) -> str:
        return self._channel

    async def start(self) -> None:
        return None

    async def stop(self) -> None:
        return None

    def health(self) -> AdapterHealth:
        return AdapterHealth(
            instance_id=self._instance_id, channel=self._channel, running=True, healthy=True
        )

    async def send_to(self, target_id: str, text: str, *, target_type: str = "") -> None:
        if self.fail:
            raise ConnectionError("synthetic disconnect")
        self.sent.append((target_type, target_id, text))

    def config_schema(self) -> tuple[ConfigFieldSchema, ...]:
        return ()


async def _gate(state: str = "auto") -> tuple[OutboundGate, AdapterManager, InMemoryAuditLog]:
    audit = InMemoryAuditLog()
    mgr = AdapterManager(audit=audit)
    adapter = _Adapter("xianyu_default", "xianyu")
    mgr.register(adapter)
    await mgr.start_adapter("xianyu_default", record_audit=False)
    gate = OutboundGate(
        adapters=mgr,
        guard_check=check_reply,
        audit=audit,
        get_session_state=lambda _umo: state,
    )
    return gate, mgr, audit


def _request(**overrides: object) -> OutboundRequest:
    base: dict[str, object] = {
        "umo": "xianyu_default:buyer:b-1",
        "text": "您好，这款有现货。",
        "actor": "test",
        "event_id": "evt-1",
        "audience": "buyer",
        "require_guard": True,
        "require_auto_state": True,
    }
    base.update(overrides)
    return OutboundRequest(**base)  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_gate_enforces_adapter_state_guard_and_idempotency() -> None:
    gate, mgr, audit = await _gate("paused")
    paused = await gate.send(_request())
    assert paused.status is OutboundStatus.BLOCKED and paused.reason == "session_paused"
    assert mgr.get("xianyu_default").sent == []  # type: ignore[union-attr]

    # 人工/运营消息在 paused 会话允许发送，但 closed 仍拒绝
    operator = await gate.send(_request(require_auto_state=False, audience="operator"))
    assert operator.status is OutboundStatus.SENT
    assert mgr.get("xianyu_default").sent == [("buyer", "b-1", "您好，这款有现货。")]  # type: ignore[union-attr]

    # 同事件幂等：不重复发送
    duplicate = await gate.send(_request(require_auto_state=False, audience="operator"))
    assert duplicate.status is OutboundStatus.DUPLICATE
    assert len(mgr.get("xianyu_default").sent) == 1  # type: ignore[union-attr]

    # 护栏拦截：不发送并写审计
    blocked = await gate.send(
        _request(
            text="这款最低价包邮，今天保证发货！",
            event_id="evt-guard",
            require_auto_state=False,
            audience="operator",
        )
    )
    assert blocked.status is OutboundStatus.BLOCKED and blocked.reason == "guard_blocked"
    assert "outbound.blocked" in audit.events()
    assert len(mgr.get("xianyu_default").sent) == 1  # type: ignore[union-attr]


@pytest.mark.asyncio
async def test_gate_blocks_stopped_adapter_and_marks_unknown_on_send_failure() -> None:
    gate, mgr, audit = await _gate("auto")
    adapter = mgr.get("xianyu_default")
    assert adapter is not None
    adapter.fail = True  # type: ignore[attr-defined]
    unknown = await gate.send(_request(event_id="evt-fail"))
    assert unknown.status is OutboundStatus.UNKNOWN and unknown.reason == "send_unconfirmed"
    assert "outbound.unknown" in audit.events()

    await mgr.stop_adapter("xianyu_default", record_audit=False)
    stopped = await gate.send(_request(event_id="evt-stopped"))
    assert stopped.status is OutboundStatus.BLOCKED and stopped.reason == "adapter_stopped"


@pytest.mark.asyncio
async def test_scheduler_uses_gate_for_guard_and_state() -> None:
    audit = InMemoryAuditLog()
    mgr = AdapterManager(audit=audit)
    adapter = _Adapter("qq_default", "qq")
    mgr.register(adapter)
    await mgr.start_adapter("qq_default", record_audit=False)
    gate = OutboundGate(
        adapters=mgr, guard_check=check_reply, audit=audit, get_session_state=lambda _umo: "auto"
    )
    scheduler = UmoScheduler(adapters=mgr, audit=audit, outbound_gate=gate, tick_seconds=0.05)

    async def bad_job() -> str:
        return "最低价包邮，今天保证发货！"

    scheduler.register(
        ScheduledJobSpec(
            job_id="bad", name="违规推送", umo="qq_default:group:G1", interval_seconds=60.0
        ),
        bad_job,
    )
    assert await scheduler.run_once("bad") is False
    assert adapter.sent == []
    assert "outbound.blocked" in audit.events()


@pytest.mark.asyncio
async def test_human_reply_uses_gate_guard_and_keeps_pause_semantics() -> None:
    audit = InMemoryAuditLog()
    machine = SessionMachine(InMemorySessionStore(), audit)
    channel = MockXianyuChannel()
    await channel.connect()
    mgr = AdapterManager(audit=audit)
    mgr.register(_Adapter("xianyu_default", "xianyu"))
    await mgr.start_adapter("xianyu_default", record_audit=False)
    gate = OutboundGate(
        adapters=mgr,
        guard_check=check_reply,
        audit=audit,
        get_session_state=lambda _umo: "auto",
    )
    dispatcher = CommandDispatcher(
        machine=machine,
        admin_ids=frozenset({"admin"}),
        audit=audit,
        sender=channel,
        profile=QQ_PROFILE,
        outbound_gate=gate,
    )
    from core.channel import ChannelEvent

    event = ChannelEvent(
        channel="qq",
        event_id="evt-human-1",
        conversation_id="group-1",
        sender_id="admin",
        text="/reply b-1 最低价包邮，今天保证发货！",
    )
    outcome = await dispatcher.handle(event)
    # 护栏拦截：不发送、不记录人工口径、不暂停
    assert outcome.handled is True
    assert outcome.reason == "failed"
    assert channel.sent == []
    session = await machine.get("b-1")
    assert session.state.value == "auto"
    assert session.last_human_reply is None
    assert "outbound.blocked" in audit.events()
