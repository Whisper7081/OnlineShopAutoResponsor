from __future__ import annotations

import asyncio

import pytest

from core.audit import InMemoryAuditLog
from core.channel import (
    QQ_PROFILE,
    WECHAT_PROFILE,
    WECOM_PROFILE,
    ChannelAttachment,
    ChannelEvent,
)
from core.dispatcher import CommandDispatcher
from core.intent import IntentKind, ProposedAction
from session.machine import SessionMachine
from session.models import SessionState
from session.store import InMemorySessionStore


class FakeSender:
    def __init__(self) -> None:
        self.texts: list[tuple[str, str]] = []
        self.images: list[tuple[str, str]] = []

    async def send_to(self, buyer_id: str, text: str) -> str:
        self.texts.append((buyer_id, text))
        return "mid-text-1"

    async def send_image_to(
        self, buyer_id: str, image_url: str, *, width: int = 0, height: int = 0
    ) -> str:
        self.images.append((buyer_id, image_url))
        return "mid-img-1"


class FakeIntentParser:
    def __init__(self, action: ProposedAction) -> None:
        self.action = action
        self.calls: list[str] = []

    async def parse(self, text: str) -> ProposedAction:
        self.calls.append(text)
        return self.action


class FakeChatResponder:
    def __init__(self, reply: str = "这是答疑回复") -> None:
        self.reply = reply
        self.calls: list[str] = []

    async def answer(self, question: str) -> str:
        self.calls.append(question)
        return self.reply


def _event(
    event_id: str,
    text: str,
    *,
    sender_id: str = "admin-1",
    channel: str = "wecom",
    attachments: tuple[ChannelAttachment, ...] = (),
) -> ChannelEvent:
    return ChannelEvent(
        channel=channel,
        event_id=event_id,
        conversation_id="chat-1",
        sender_id=sender_id,
        text=text,
        attachments=attachments,
        is_group=True,
        reply_token=f"req-{event_id}",
        raw_type="text",
    )


def _make_dispatcher(
    *,
    profile=WECOM_PROFILE,
    admin_ids: frozenset[str] = frozenset({"admin-1"}),
    allow_all_members: bool = False,
    intent_parser: FakeIntentParser | None = None,
    nl_enabled: bool = False,
    chat_responder: FakeChatResponder | None = None,
    chat_enabled: bool = False,
) -> tuple[CommandDispatcher, SessionMachine, InMemoryAuditLog, FakeSender]:
    audit = InMemoryAuditLog()
    machine = SessionMachine(InMemorySessionStore(), audit=audit)
    sender = FakeSender()
    dispatcher = CommandDispatcher(
        machine=machine,
        admin_ids=admin_ids,
        allow_all_members=allow_all_members,
        audit=audit,
        sender=sender,
        intent_parser=intent_parser,
        nl_enabled=nl_enabled,
        chat_responder=chat_responder,
        chat_enabled=chat_enabled,
        profile=profile,
    )
    return dispatcher, machine, audit, sender


@pytest.mark.asyncio
async def test_wecom_profile_commands_and_audit_prefixes() -> None:
    dispatcher, machine, audit, sender = _make_dispatcher(profile=WECOM_PROFILE)

    help_out = await dispatcher.handle(_event("e-help", "/help"))
    assert help_out.handled is False
    assert help_out.reason == "help"
    assert help_out.reply and "pause" in help_out.reply

    pause_out = await dispatcher.handle(_event("e-pause", "/pause buyer-1"))
    assert pause_out.handled is True
    assert (await machine.get("buyer-1")).state is SessionState.PAUSED
    assert (await machine.get("buyer-1")).pause_reason == "wecom_command"

    status_out = await dispatcher.handle(_event("e-status", "/status buyer-1"))
    assert status_out.handled is True
    assert status_out.reply and "paused" in status_out.reply

    resume_out = await dispatcher.handle(_event("e-resume", "/resume buyer-1"))
    assert resume_out.handled is True
    assert (await machine.get("buyer-1")).state is SessionState.AUTO

    reply_out = await dispatcher.handle(_event("e-reply", "/reply buyer-1 马上为您发货"))
    assert reply_out.handled is True
    assert sender.texts == [("buyer-1", "马上为您发货")]
    assert (await machine.get("buyer-1")).pause_reason == "wecom_human_reply"

    await machine.resume("buyer-1", actor="test")
    note_out = await dispatcher.handle(_event("e-note", "/note buyer-1 已电话确认"))
    assert note_out.handled is True
    assert (await machine.get("buyer-1")).pause_reason == "wecom_human_note"

    await machine.resume("buyer-1", actor="test")
    copy_out = await dispatcher.handle(
        _event(
            "e-copy",
            "/copysend buyer-1 效果图如下",
            attachments=(
                ChannelAttachment(url="https://example.invalid/a.png", content_type="image/png"),
            ),
        )
    )
    assert copy_out.handled is True
    assert sender.texts[-1] == ("buyer-1", "效果图如下")
    assert sender.images == [("buyer-1", "https://example.invalid/a.png")]
    assert (await machine.get("buyer-1")).pause_reason == "wecom_human_copy"

    command_entries = [e for e in audit.read_all() if e.event == "wecom.command"]
    assert command_entries
    assert all(e.actor == "wecom:admin-1" for e in command_entries)
    assert "qq.command" not in audit.events()


@pytest.mark.asyncio
async def test_qq_profile_keeps_qq_prefixes() -> None:
    dispatcher, machine, audit, _sender = _make_dispatcher(profile=QQ_PROFILE)

    out = await dispatcher.handle(_event("q-1", "/pause buyer-q", channel="qq"))
    assert out.handled is True
    assert (await machine.get("buyer-q")).pause_reason == "qq_command"
    entries = [e for e in audit.read_all() if e.event == "qq.command"]
    assert entries
    assert entries[0].actor == "qq:admin-1"
    assert "wecom.command" not in audit.events()


@pytest.mark.asyncio
async def test_wecom_profile_whitelist_and_allow_all() -> None:
    dispatcher, machine, audit, _sender = _make_dispatcher(
        profile=WECOM_PROFILE,
        admin_ids=frozenset({"admin-1"}),
        allow_all_members=False,
    )

    denied = await dispatcher.handle(_event("e-deny", "/pause buyer-1", sender_id="guest-1"))
    assert denied.handled is False
    assert denied.reason == "not_admin"
    assert "wecom.command.denied" in audit.events()
    denied_entry = next(e for e in audit.read_all() if e.event == "wecom.command.denied")
    assert denied_entry.actor == "wecom:guest-1"
    assert (await machine.get("buyer-1")).state is SessionState.AUTO

    open_dispatcher, open_machine, _open_audit, _open_sender = _make_dispatcher(
        profile=WECOM_PROFILE,
        admin_ids=frozenset(),
        allow_all_members=True,
    )
    allowed = await open_dispatcher.handle(_event("e-allow", "/pause buyer-2", sender_id="guest-1"))
    assert allowed.handled is True
    assert (await open_machine.get("buyer-2")).pause_reason == "wecom_command"


@pytest.mark.asyncio
async def test_duplicate_event_id_is_ignored() -> None:
    dispatcher, _machine, audit, _sender = _make_dispatcher(profile=WECOM_PROFILE)

    first = await dispatcher.handle(_event("dup-1", "/pause buyer-1"))
    second = await dispatcher.handle(_event("dup-1", "/pause buyer-1"))

    assert first.handled is True
    assert second.handled is False
    assert second.reason == "duplicate"
    assert "wecom.command.duplicate" in audit.events()


@pytest.mark.asyncio
async def test_wecom_natural_language_confirm_flow() -> None:
    parser = FakeIntentParser(
        ProposedAction(kind=IntentKind.PAUSE, buyer_id="buyer-nl", reason="管理员要求暂停")
    )
    dispatcher, machine, audit, _sender = _make_dispatcher(
        profile=WECOM_PROFILE,
        intent_parser=parser,
        nl_enabled=True,
    )

    proposed = await dispatcher.handle(_event("nl-1", "帮我把 buyer-nl 先停一下"))
    assert proposed.handled is False
    assert proposed.reason == "nl_proposed"
    assert proposed.reply and "buyer-nl" in proposed.reply
    assert (await machine.get("buyer-nl")).state is SessionState.AUTO

    confirmed = await dispatcher.handle(_event("nl-2", "yes"))
    assert confirmed.handled is True
    assert (await machine.get("buyer-nl")).state is SessionState.PAUSED
    assert (await machine.get("buyer-nl")).pause_reason == "wecom_command"
    assert "wecom.nl.confirmed" in audit.events()


@pytest.mark.asyncio
async def test_wecom_group_chat_answers_without_mutating_session() -> None:
    responder = FakeChatResponder(reply="定制工期请以店铺页面为准")
    dispatcher, machine, audit, _sender = _make_dispatcher(
        profile=WECOM_PROFILE,
        chat_responder=responder,
        chat_enabled=True,
    )

    out = await dispatcher.handle(_event("chat-1", "这个商品能定制吗"))
    assert out.handled is False
    assert out.reason == "chat"
    assert out.reply == "定制工期请以店铺页面为准"
    assert responder.calls == ["这个商品能定制吗"]
    assert "wecom.chat" in audit.events()
    assert await machine.list_sessions() == []


@pytest.mark.asyncio
async def test_cross_channel_conflict_blocks_other_channel_and_allows_takeover() -> None:
    audit = InMemoryAuditLog()
    machine = SessionMachine(InMemorySessionStore(), audit=audit)
    sender = FakeSender()
    qq_dispatcher = CommandDispatcher(
        machine=machine,
        admin_ids=frozenset({"qq-admin"}),
        audit=audit,
        sender=sender,
        profile=QQ_PROFILE,
    )
    wecom_dispatcher = CommandDispatcher(
        machine=machine,
        admin_ids=frozenset({"wc-admin"}),
        audit=audit,
        sender=sender,
        profile=WECOM_PROFILE,
    )

    # 1. QQ 渠道回复买家，自动接管并锁定会话
    first = await qq_dispatcher.handle(
        _event("q-reply-1", "/reply buyer-c 你好，我来跟进", sender_id="qq-admin", channel="qq")
    )
    assert first.handled is True
    assert first.reason == "ok"
    assert sender.texts == [("buyer-c", "你好，我来跟进")]

    # 同渠道（QQ）可继续回复
    second_qq = await qq_dispatcher.handle(
        _event("q-reply-2", "/reply buyer-c 补充一下发货时间", sender_id="qq-admin", channel="qq")
    )
    assert second_qq.handled is True
    assert second_qq.reason == "ok"
    assert len(sender.texts) == 2

    # 2. 企业微信尝试 reply / note / copysend / pause 均被拦截，不发闲鱼消息
    for idx, cmd in enumerate(
        [
            "/reply buyer-c 企微这边也回一句",
            "/note buyer-c 企微记口径",
            "/copysend buyer-c 企微转发",
            "/pause buyer-c",
        ],
        start=1,
    ):
        blocked = await wecom_dispatcher.handle(
            _event(f"w-block-{idx}", cmd, sender_id="wc-admin", channel="wecom")
        )
        assert blocked.handled is True
        assert blocked.reason == "failed"
        assert blocked.reply and "QQ" in blocked.reply and "takeover buyer-c" in blocked.reply
    assert len(sender.texts) == 2
    assert "wecom.channel.conflict" in audit.events()

    # status 仍可跨渠道只读查看，并显示当前接管渠道
    status_out = await wecom_dispatcher.handle(
        _event("w-status", "/status buyer-c", sender_id="wc-admin", channel="wecom")
    )
    assert status_out.handled is True
    assert status_out.reply and "接管渠道：QQ（qq:qq-admin）" in status_out.reply

    # 3. 企业微信显式 takeover 后接管成功，随后企微可发、QQ 被拦截
    takeover = await wecom_dispatcher.handle(
        _event("w-takeover", "/接管 buyer-c", sender_id="wc-admin", channel="wecom")
    )
    assert takeover.handled is True
    assert takeover.reason == "ok"
    assert takeover.reply and "原接管渠道：QQ 已暂停" in takeover.reply

    wc_reply = await wecom_dispatcher.handle(
        _event(
            "w-reply-ok",
            "/reply buyer-c 现由企微继续处理",
            sender_id="wc-admin",
            channel="wecom",
        )
    )
    assert wc_reply.handled is True
    assert wc_reply.reason == "ok"
    assert sender.texts[-1] == ("buyer-c", "现由企微继续处理")

    qq_blocked = await qq_dispatcher.handle(
        _event("q-blocked", "/reply buyer-c QQ 再发试试", sender_id="qq-admin", channel="qq")
    )
    assert qq_blocked.reason == "failed"
    assert qq_blocked.reply and "企业微信" in qq_blocked.reply
    assert "qq.channel.conflict" in audit.events()

    # 4. resume 释放渠道锁后，QQ 可重新回复
    resumed = await wecom_dispatcher.handle(
        _event("w-resume", "/resume buyer-c", sender_id="wc-admin", channel="wecom")
    )
    assert resumed.reason == "ok"
    qq_after_resume = await qq_dispatcher.handle(
        _event(
            "q-after-resume",
            "/reply buyer-c 恢复后再次介入",
            sender_id="qq-admin",
            channel="qq",
        )
    )
    assert qq_after_resume.reason == "ok"
    assert sender.texts[-1] == ("buyer-c", "恢复后再次介入")


@pytest.mark.asyncio
async def test_wechat_takeover_participates_in_shared_channel_lock() -> None:
    audit = InMemoryAuditLog()
    machine = SessionMachine(InMemorySessionStore(), audit=audit)
    sender = FakeSender()
    wechat_dispatcher = CommandDispatcher(
        machine=machine,
        admin_ids=frozenset({"wx-admin"}),
        audit=audit,
        sender=sender,
        profile=WECHAT_PROFILE,
    )
    qq_dispatcher = CommandDispatcher(
        machine=machine,
        admin_ids=frozenset({"qq-admin"}),
        audit=audit,
        sender=sender,
        profile=QQ_PROFILE,
    )

    first = await wechat_dispatcher.handle(
        _event(
            "wx-reply-1",
            "/reply buyer-wx 个人微信先接管",
            sender_id="wx-admin",
            channel="wechat",
        )
    )
    assert first.handled is True
    assert first.reason == "ok"
    assert sender.texts == [("buyer-wx", "个人微信先接管")]

    status_out = await qq_dispatcher.handle(
        _event("qq-status-wx", "/status buyer-wx", sender_id="qq-admin", channel="qq")
    )
    assert status_out.reply and "接管渠道：个人微信（wechat:wx-admin）" in status_out.reply

    blocked = await qq_dispatcher.handle(
        _event(
            "qq-blocked-by-wx",
            "/reply buyer-wx QQ 不应发出",
            sender_id="qq-admin",
            channel="qq",
        )
    )
    assert blocked.handled is True
    assert blocked.reason == "failed"
    assert blocked.reply and "个人微信" in blocked.reply and "takeover buyer-wx" in blocked.reply
    assert sender.texts == [("buyer-wx", "个人微信先接管")]
    assert "qq.channel.conflict" in audit.events()

    takeover = await qq_dispatcher.handle(
        _event("qq-takeover-wx", "/takeover buyer-wx", sender_id="qq-admin", channel="qq")
    )
    assert takeover.reason == "ok"
    assert takeover.reply and "原接管渠道：个人微信 已暂停" in takeover.reply

    blocked_back = await wechat_dispatcher.handle(
        _event(
            "wx-blocked-by-qq",
            "/reply buyer-wx 个人微信不应发出",
            sender_id="wx-admin",
            channel="wechat",
        )
    )
    assert blocked_back.reason == "failed"
    assert blocked_back.reply and "QQ" in blocked_back.reply
    assert "wechat.channel.conflict" in audit.events()


@pytest.mark.asyncio
async def test_agent_paused_session_allows_any_channel_and_concurrent_race_is_serialized() -> None:
    audit = InMemoryAuditLog()
    machine = SessionMachine(InMemorySessionStore(), audit=audit)

    class SlowSender(FakeSender):
        async def send_to(self, buyer_id: str, text: str) -> str:
            await asyncio.sleep(0.02)
            return await super().send_to(buyer_id, text)

    sender = SlowSender()
    qq_dispatcher = CommandDispatcher(
        machine=machine,
        admin_ids=frozenset({"qq-admin"}),
        audit=audit,
        sender=sender,
        profile=QQ_PROFILE,
    )
    wecom_dispatcher = CommandDispatcher(
        machine=machine,
        admin_ids=frozenset({"wc-admin"}),
        audit=audit,
        sender=sender,
        profile=WECOM_PROFILE,
    )

    # AI 自动捞人暂停（actor=agent）不锁定任何人工渠道，企微和 QQ 并发抢答时只允许一个发出
    await machine.pause("buyer-race", reason="llm_error", actor="agent")

    qq_out, wc_out = await asyncio.gather(
        qq_dispatcher.handle(
            _event("race-q", "/reply buyer-race QQ抢答", sender_id="qq-admin", channel="qq")
        ),
        wecom_dispatcher.handle(
            _event("race-w", "/reply buyer-race 企微抢答", sender_id="wc-admin", channel="wecom")
        ),
    )

    reasons = sorted([qq_out.reason or "", wc_out.reason or ""])
    assert reasons == ["failed", "ok"]
    assert len(sender.texts) == 1


@pytest.mark.asyncio
async def test_natural_language_status_runs_without_confirmation() -> None:
    parser = FakeIntentParser(
        ProposedAction(kind=IntentKind.STATUS, buyer_id="buyer-1", reason="查询状态")
    )
    dispatcher, _machine, audit, _sender = _make_dispatcher(
        profile=WECOM_PROFILE, nl_enabled=True, intent_parser=parser
    )

    out = await dispatcher.handle(_event("nl-status", "buyer-1 现在什么情况？"))

    assert out.handled is True
    assert out.reply and "buyer-1" in out.reply
    assert "wecom.nl.proposed" not in audit.events()
    assert parser.calls == ["buyer-1 现在什么情况？"]
