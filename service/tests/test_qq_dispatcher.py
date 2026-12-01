"""指令派发测试：白名单、幂等去重、状态机联动、回复口径。"""

from __future__ import annotations

from collections.abc import Iterable

from core.audit import InMemoryAuditLog
from qq.commands import USAGE_TEXT
from qq.dispatcher import CommandDispatcher
from qq.events import QQCommandEvent
from qq.notify import QQGroupNotifier
from session.machine import SessionMachine
from session.models import SessionState
from tests.fakes import RecordingQQBotClient
from xianyu.protocol import InboundMessage

BUYER = "buyer-1"


def event(
    text: str,
    *,
    sender: str = "admin-1",
    event_id: str = "evt-1",
    group: str = "group-1",
) -> QQCommandEvent:
    return QQCommandEvent(
        event_type="GROUP_AT_MESSAGE_CREATE",
        event_id=event_id,
        sender_id=sender,
        group_openid=group,
        text=text,
    )


def make_dispatcher(
    machine: SessionMachine,
    audit: InMemoryAuditLog,
    *,
    admins: Iterable[str] = ("admin-1",),
    with_notifier: bool = True,
    dedupe_limit: int = 256,
) -> tuple[CommandDispatcher, RecordingQQBotClient]:
    client = RecordingQQBotClient()
    notifier = (
        QQGroupNotifier(
            client=client,
            group_openid="group-1",
            audit=audit,
            text_limit=800,
        )
        if with_notifier
        else None
    )
    dispatcher = CommandDispatcher(
        machine=machine,
        admin_ids=frozenset(admins),
        audit=audit,
        notifier=notifier,
        dedupe_limit=dedupe_limit,
    )
    return dispatcher, client


async def test_admin_pause_pauses_session_and_replies(
    machine: SessionMachine, audit: InMemoryAuditLog
) -> None:
    dispatcher, _ = make_dispatcher(machine, audit)

    outcome = await dispatcher.handle(event("pause buyer-1"))

    assert outcome.handled is True
    assert outcome.reply is not None and "已暂停" in outcome.reply
    session = await machine.get(BUYER)
    assert session.state is SessionState.PAUSED
    assert session.pause_reason == "qq_command"
    assert "qq.command" in audit.events()
    pause_entries = [entry for entry in audit.entries if entry.event == "session.pause"]
    assert pause_entries[0].actor == "qq:admin-1"


async def test_resume_uses_last_human_reply_as_baseline(
    machine: SessionMachine, audit: InMemoryAuditLog
) -> None:
    await machine.pause(BUYER, reason="agent_unsure", actor="agent")
    await machine.record_human_reply(BUYER, "亲，这款可以定制，稍后给您报价格", actor="human")
    dispatcher, _ = make_dispatcher(machine, audit)

    outcome = await dispatcher.handle(event("resume buyer-1"))

    assert outcome.handled is True
    assert outcome.reply is not None
    assert "已恢复" in outcome.reply
    assert "口径基准" in outcome.reply
    assert "亲，这款可以定制" in outcome.reply
    session = await machine.get(BUYER)
    assert session.state is SessionState.AUTO
    assert session.pause_reason is None


async def test_resume_without_human_reply_states_default_rules(
    machine: SessionMachine, audit: InMemoryAuditLog
) -> None:
    await machine.pause(BUYER, reason="manual", actor="desktop")
    dispatcher, _ = make_dispatcher(machine, audit)

    outcome = await dispatcher.handle(event("resume buyer-1"))

    assert outcome.reply is not None
    assert "无真人回复" in outcome.reply


async def test_status_reports_state_and_recent_messages(
    machine: SessionMachine, audit: InMemoryAuditLog
) -> None:
    await machine.record_inbound(
        InboundMessage(msg_id="m-1", buyer_id=BUYER, buyer_nick="买家", text="这个多少钱")
    )
    await machine.pause(BUYER, reason="agent_unsure", actor="agent")
    dispatcher, _ = make_dispatcher(machine, audit)

    outcome = await dispatcher.handle(event("status buyer-1"))

    assert outcome.reply is not None
    assert "paused" in outcome.reply
    assert "agent_unsure" in outcome.reply
    assert "这个多少钱" in outcome.reply


async def test_non_admin_is_ignored_and_alerted(
    machine: SessionMachine, audit: InMemoryAuditLog
) -> None:
    dispatcher, client = make_dispatcher(machine, audit)

    outcome = await dispatcher.handle(event("pause buyer-1", sender="stranger"))

    assert outcome.handled is False
    assert outcome.reply is None
    assert (await machine.get(BUYER)).state is SessionState.AUTO
    assert "qq.command.denied" in audit.events()
    assert any("被拒绝" in text for text in client.sent_texts)


async def test_empty_whitelist_denies_everyone(
    machine: SessionMachine, audit: InMemoryAuditLog
) -> None:
    dispatcher, _ = make_dispatcher(machine, audit, admins=())

    outcome = await dispatcher.handle(event("pause buyer-1", sender="admin-1"))

    assert outcome.handled is False
    assert (await machine.get(BUYER)).state is SessionState.AUTO


async def test_invalid_command_returns_usage_without_touching_state(
    machine: SessionMachine, audit: InMemoryAuditLog
) -> None:
    dispatcher, _ = make_dispatcher(machine, audit)

    outcome = await dispatcher.handle(event("pause"))

    assert outcome.handled is False
    assert outcome.reason == "invalid"
    assert outcome.reply is not None
    assert "缺少买家 ID" in outcome.reply
    assert "qq.command.invalid" in audit.events()
    assert (await machine.get(BUYER)).state is SessionState.AUTO


async def test_help_returns_usage(
    machine: SessionMachine, audit: InMemoryAuditLog
) -> None:
    dispatcher, _ = make_dispatcher(machine, audit)

    outcome = await dispatcher.handle(event("help"))

    assert outcome.handled is False
    assert outcome.reason == "help"
    assert outcome.reply == USAGE_TEXT


async def test_plain_chat_is_not_treated_as_command(
    machine: SessionMachine, audit: InMemoryAuditLog
) -> None:
    dispatcher, client = make_dispatcher(machine, audit)

    outcome = await dispatcher.handle(event("今天的单子有点多"))

    assert outcome.handled is False
    assert outcome.reason == "not_command"
    assert audit.entries == []
    assert client.sent_texts == []


async def test_duplicate_event_is_processed_once(
    machine: SessionMachine, audit: InMemoryAuditLog
) -> None:
    dispatcher, _ = make_dispatcher(machine, audit)
    same = event("pause buyer-1", event_id="evt-dup")

    first = await dispatcher.handle(same)
    second = await dispatcher.handle(same)

    assert first.handled is True
    assert second.handled is False
    assert second.reason == "duplicate"
    assert audit.events().count("session.pause") == 1
    assert "qq.command.duplicate" in audit.events()


async def test_dedupe_window_is_bounded(
    machine: SessionMachine, audit: InMemoryAuditLog
) -> None:
    dispatcher, _ = make_dispatcher(machine, audit, dedupe_limit=2)

    await dispatcher.handle(event("status buyer-1", event_id="e1"))
    await dispatcher.handle(event("status buyer-1", event_id="e2"))
    await dispatcher.handle(event("status buyer-1", event_id="e3"))
    replayed = await dispatcher.handle(event("status buyer-1", event_id="e1"))

    assert replayed.reason != "duplicate"


async def test_transition_error_is_reported_not_raised(
    machine: SessionMachine, audit: InMemoryAuditLog
) -> None:
    dispatcher, _ = make_dispatcher(machine, audit)

    outcome = await dispatcher.handle(event("resume buyer-1"))

    assert outcome.handled is True
    assert outcome.reason == "transition_error"
    assert outcome.reply is not None
    assert "失败" in outcome.reply
    assert "qq.command.failed" in audit.events()


async def test_notifier_failure_does_not_break_denial(
    machine: SessionMachine, audit: InMemoryAuditLog
) -> None:
    client = RecordingQQBotClient(raise_exc=RuntimeError("qq down"))
    notifier = QQGroupNotifier(client=client, group_openid="group-1", audit=audit)
    dispatcher = CommandDispatcher(
        machine=machine,
        admin_ids=frozenset({"admin-1"}),
        audit=audit,
        notifier=notifier,
    )

    outcome = await dispatcher.handle(event("pause buyer-1", sender="stranger"))

    assert outcome.reason == "not_admin"
    assert "qq.command.denied" in audit.events()
