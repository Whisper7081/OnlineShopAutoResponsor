from __future__ import annotations

import pytest

from core.audit import InMemoryAuditLog
from core.channel import WECHAT_PROFILE
from core.dispatcher import CommandDispatcher
from session.machine import SessionMachine
from session.store import InMemorySessionStore
from wechat.ingest import handle_wechat_event
from wechat.models import WechatInboundEvent
from wechat.ports import WechatSendResult, WechatStatus
from wechat.runtime import WechatRuntime
from wechat.targets import WechatTarget, WechatTargetKind


class DummyBridge:
    async def send(
        self,
        target: WechatTarget,
        text: str,
        *,
        request_id: str | None = None,
        urgent: bool = False,
    ) -> WechatSendResult:
        del urgent
        return WechatSendResult(ok=True, attempts=1, request_id=request_id or "x")

    async def status(self) -> WechatStatus:
        return WechatStatus(ok=True, logged_in=True, ready=True)

    async def aclose(self) -> None:
        return None


def _runtime(
    *,
    audit: InMemoryAuditLog,
    machine: SessionMachine | None,
    targets: tuple[WechatTarget, ...],
    admins: frozenset[str] = frozenset({"admin-1"}),
) -> WechatRuntime:
    dispatcher = (
        CommandDispatcher(
            machine=machine,
            admin_ids=admins,
            audit=audit,
            profile=WECHAT_PROFILE,
        )
        if machine is not None
        else None
    )
    return WechatRuntime(
        client=DummyBridge(),
        notifier=None,
        targets=targets,
        dispatcher=dispatcher,
    )


def _event(
    *,
    event_id: str = "m-1",
    conversation_kind: str = "room",
    conversation_id: str = "room-id",
    conversation_name: str = "运营群",
    conversation_alias: str = "",
    sender_id: str = "admin-1",
    text: str = "/pause buyer-1",
) -> WechatInboundEvent:
    return WechatInboundEvent(
        event_id=event_id,
        conversation_kind=conversation_kind,
        conversation_id=conversation_id,
        conversation_name=conversation_name,
        conversation_alias=conversation_alias,
        sender_id=sender_id,
        text=text,
    )


@pytest.mark.asyncio
async def test_wechat_group_pause_resume_updates_session_and_replies() -> None:
    audit = InMemoryAuditLog()
    machine = SessionMachine(InMemorySessionStore(), audit)
    runtime = _runtime(
        audit=audit,
        machine=machine,
        targets=(WechatTarget(kind=WechatTargetKind.ROOM, target="运营群"),),
    )

    paused = await handle_wechat_event(runtime=runtime, audit=audit, payload=_event())
    assert paused.handled is True
    assert paused.reply and "buyer-1" in paused.reply
    session = await machine.get("buyer-1")
    assert session.state.value == "paused"
    assert session.pause_reason == "wechat_command"
    assert session.paused_by == "wechat:admin-1"

    resumed = await handle_wechat_event(
        runtime=runtime,
        audit=audit,
        payload=_event(event_id="m-2", text="/resume buyer-1"),
    )
    assert resumed.handled is True
    assert resumed.reply and "已恢复" in resumed.reply
    assert (await machine.get("buyer-1")).state.value == "auto"
    assert "wechat.command" in audit.events()


@pytest.mark.asyncio
async def test_wechat_contact_target_matches_alias_and_non_admin_is_denied() -> None:
    audit = InMemoryAuditLog()
    machine = SessionMachine(InMemorySessionStore(), audit)
    runtime = _runtime(
        audit=audit,
        machine=machine,
        targets=(WechatTarget(kind=WechatTargetKind.CONTACT, target="老板"),),
        admins=frozenset({"wxid-contact-1"}),
    )
    event = _event(
        conversation_kind="contact",
        conversation_id="wxid-contact-1",
        conversation_name="某个昵称",
        conversation_alias="老板",
        sender_id="wxid-contact-1",
        text="/pause buyer-contact",
    )
    result = await handle_wechat_event(runtime=runtime, audit=audit, payload=event)
    assert result.handled is True
    assert (await machine.get("buyer-contact")).state.value == "paused"

    denied = await handle_wechat_event(
        runtime=runtime,
        audit=audit,
        payload=_event(
            event_id="m-denied",
            conversation_kind="contact",
            conversation_id="wxid-contact-1",
            conversation_name="某个昵称",
            conversation_alias="老板",
            sender_id="not-admin",
            text="/pause buyer-denied",
        ),
    )
    assert denied.handled is False
    assert denied.reason == "not_admin"
    assert (await machine.get("buyer-denied")).state.value == "auto"


@pytest.mark.asyncio
async def test_wechat_event_from_other_conversation_is_ignored() -> None:
    audit = InMemoryAuditLog()
    machine = SessionMachine(InMemorySessionStore(), audit)
    runtime = _runtime(
        audit=audit,
        machine=machine,
        targets=(WechatTarget(kind=WechatTargetKind.ROOM, target="运营群"),),
    )

    result = await handle_wechat_event(
        runtime=runtime,
        audit=audit,
        payload=_event(conversation_id="other-room", conversation_name="其他群"),
    )

    assert result.handled is False
    assert result.reason == "other_conversation"
    assert "wechat.event.ignored" in audit.events()
    assert (await machine.get("buyer-1")).state.value == "auto"


@pytest.mark.asyncio
async def test_wechat_event_without_dispatcher_is_reported_not_executed() -> None:
    audit = InMemoryAuditLog()
    runtime = _runtime(audit=audit, machine=None, targets=())

    result = await handle_wechat_event(runtime=runtime, audit=audit, payload=_event())

    assert result.ok is False
    assert result.reason == "commands_disabled"
    assert "wechat.event.ignored" in audit.events()


@pytest.mark.asyncio
async def test_wechat_audit_records_sender_and_event_identifiers() -> None:
    """联系人标识与事件 ID 可按审计需要记录，防止回归时被再次脱敏。"""
    audit = InMemoryAuditLog()
    machine = SessionMachine(InMemorySessionStore(), audit)
    runtime = _runtime(
        audit=audit,
        machine=machine,
        targets=(WechatTarget(kind=WechatTargetKind.ROOM, target="运营群"),),
        admins=frozenset({"admin-1"}),
    )

    allowed = await handle_wechat_event(
        runtime=runtime, audit=audit, payload=_event(event_id="evt-keep-1")
    )
    assert allowed.handled is True
    command_entry = next(e for e in audit.read_all() if e.event == "wechat.command")
    assert command_entry.actor == "wechat:admin-1"
    assert (await machine.get("buyer-1")).paused_by == "wechat:admin-1"

    denied = await handle_wechat_event(
        runtime=runtime,
        audit=audit,
        payload=_event(
            event_id="evt-keep-2", sender_id="guest-9", text="/pause buyer-denied"
        ),
    )
    assert denied.reason == "not_admin"
    denied_entry = next(e for e in audit.read_all() if e.event == "wechat.command.denied")
    assert denied_entry.actor == "wechat:guest-9"
    assert denied_entry.extra["sender_id"] == "guest-9"
    assert denied_entry.extra["event_id"] == "evt-keep-2"

    duplicate = await handle_wechat_event(
        runtime=runtime, audit=audit, payload=_event(event_id="evt-keep-1")
    )
    assert duplicate.reason == "duplicate"
    duplicate_entry = next(
        e for e in audit.read_all() if e.event == "wechat.command.duplicate"
    )
    assert duplicate_entry.summary == "evt-keep-1"
