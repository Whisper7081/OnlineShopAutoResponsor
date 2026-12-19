"""指令派发测试：白名单、幂等去重、状态机联动、真人回复代发与口径登记。"""

from __future__ import annotations

from collections.abc import Iterable

from core.audit import InMemoryAuditLog
from core.intent import IntentKind, ProposedAction
from qq.commands import USAGE_TEXT
from qq.dispatcher import CommandDispatcher
from qq.events import QQAttachment, QQCommandEvent
from qq.notify import QQGroupNotifier
from session.machine import SessionMachine
from session.models import SessionState
from tests.fakes import RecordingQQBotClient
from xianyu.mock import MockXianyuChannel
from xianyu.protocol import InboundMessage

BUYER = "buyer-1"


class FailingSender:
    async def send_to(self, buyer_id: str, text: str) -> str:
        raise RuntimeError("pyxianyu 未就绪")

    async def send_image_to(
        self, buyer_id: str, image_url: str, *, width: int = 0, height: int = 0
    ) -> str:
        raise RuntimeError("pyxianyu 未就绪")


class RecordingSender:
    """记录 copysend 的文字/图片；`fail_images` 用于验证“部分图片失败”的降级。"""

    def __init__(self, *, fail_images: bool = False) -> None:
        self.texts: list[tuple[str, str]] = []
        self.images: list[tuple[str, str]] = []
        self.fail_images = fail_images

    async def send_to(self, buyer_id: str, text: str) -> str:
        self.texts.append((buyer_id, text))
        return f"txt-{len(self.texts)}"

    async def send_image_to(
        self, buyer_id: str, image_url: str, *, width: int = 0, height: int = 0
    ) -> str:
        if self.fail_images:
            raise RuntimeError("图片链接可能已过期")
        self.images.append((buyer_id, image_url))
        return f"img-{len(self.images)}"


class StubIntentParser:
    """按顺序返回预设动作，并记录被解析的原文。"""

    def __init__(self, actions: list[ProposedAction | Exception]) -> None:
        self._actions = list(actions)
        self.calls: list[str] = []

    async def parse(self, text: str) -> ProposedAction:
        self.calls.append(text)
        if not self._actions:
            raise AssertionError("StubIntentParser 没有更多预设动作")
        item = self._actions.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


class FakeClock:
    def __init__(self, start: float = 1000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class StubChatResponder:
    """记录被问的内容，按预设返回或抛错。"""

    def __init__(self, answers: list[str | Exception] | None = None) -> None:
        self._answers = list(answers or ["这是内部答疑内容。"])
        self.questions: list[str] = []

    async def answer(self, question: str) -> str:
        self.questions.append(question)
        if not self._answers:
            raise AssertionError("StubChatResponder 没有更多预设回答")
        item = self._answers.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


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
    sender: object = None,
    nl_enabled: bool = False,
    parser: object = None,
    confirm_ttl: float = 120.0,
    clock: object = None,
    chat_responder: object = None,
    chat_enabled: bool = False,
    chat_min_interval: float = 5.0,
    chat_group_per_minute: int = 20,
    chat_max_chars: int = 300,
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
        sender=sender,  # type: ignore[arg-type]  # 测试替身只实现 send_to
        intent_parser=parser,  # type: ignore[arg-type]
        nl_enabled=nl_enabled,
        confirm_ttl_seconds=confirm_ttl,
        chat_responder=chat_responder,  # type: ignore[arg-type]
        chat_enabled=chat_enabled,
        chat_max_chars=chat_max_chars,
        chat_min_interval_seconds=chat_min_interval,
        chat_group_per_minute=chat_group_per_minute,
        dedupe_limit=dedupe_limit,
        clock=clock or FakeClock(),  # type: ignore[arg-type]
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
    assert outcome.reason == "failed"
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


# --------------------------------------------------------------- 真人接管闭环
async def test_note_records_human_reply_and_pauses(
    machine: SessionMachine, audit: InMemoryAuditLog, channel: MockXianyuChannel
) -> None:
    dispatcher, _ = make_dispatcher(machine, audit)  # note 不需要闲鱼通道

    outcome = await dispatcher.handle(event("note buyer-1 已和买家说好明天发货"))

    assert outcome.handled is True
    assert outcome.reply is not None
    assert "已登记真人口径" in outcome.reply
    session = await machine.get(BUYER)
    assert session.state is SessionState.PAUSED
    assert session.pause_reason == "qq_human_note"
    assert session.last_human_reply is not None
    assert session.last_human_reply.text == "已和买家说好明天发货"
    assert "reply.human" in audit.events()
    assert channel.sent == []  # note 不代发


async def test_reply_sends_to_buyer_and_records_human_reply(
    machine: SessionMachine, audit: InMemoryAuditLog, channel: MockXianyuChannel
) -> None:
    dispatcher, _ = make_dispatcher(machine, audit, sender=channel)

    outcome = await dispatcher.handle(event("reply buyer-1 亲，可以定制刻字，稍等"))

    assert outcome.handled is True
    assert outcome.reply is not None
    assert "已代发" in outcome.reply
    assert channel.sent == [(BUYER, "亲，可以定制刻字，稍等")]
    session = await machine.get(BUYER)
    assert session.state is SessionState.PAUSED
    assert session.pause_reason == "qq_human_reply"
    assert session.last_human_reply is not None
    assert session.last_human_reply.text == "亲，可以定制刻字，稍等"


async def test_reply_failure_does_not_record_or_pause(
    machine: SessionMachine, audit: InMemoryAuditLog
) -> None:
    dispatcher, _ = make_dispatcher(machine, audit, sender=FailingSender())

    outcome = await dispatcher.handle(event("reply buyer-1 在吗"))

    assert outcome.handled is True
    assert outcome.reason == "failed"
    assert outcome.reply is not None
    assert "失败" in outcome.reply
    session = await machine.get(BUYER)
    assert session.state is SessionState.AUTO  # 没发出去就不写历史、不暂停
    assert session.last_human_reply is None
    assert "qq.command.failed" in audit.events()


async def test_reply_without_xianyu_channel_is_reported(
    machine: SessionMachine, audit: InMemoryAuditLog
) -> None:
    dispatcher, _ = make_dispatcher(machine, audit)

    outcome = await dispatcher.handle(event("reply buyer-1 在吗"))

    assert outcome.reason == "failed"
    assert outcome.reply is not None
    assert "未接入闲鱼发送通道" in outcome.reply


async def test_note_rejected_on_closed_session(
    machine: SessionMachine, audit: InMemoryAuditLog
) -> None:
    await machine.close(BUYER, actor="tester", reason="done")
    dispatcher, _ = make_dispatcher(machine, audit)

    outcome = await dispatcher.handle(event("note buyer-1 备注"))

    assert outcome.reason == "failed"
    assert outcome.reply is not None
    assert "已关闭" in outcome.reply
    assert (await machine.get(BUYER)).last_human_reply is None


async def test_reply_on_closed_session_is_rejected_before_send(
    machine: SessionMachine, audit: InMemoryAuditLog, channel: MockXianyuChannel
) -> None:
    await machine.close(BUYER, actor="tester", reason="done")
    dispatcher, _ = make_dispatcher(machine, audit, sender=channel)

    outcome = await dispatcher.handle(event("reply buyer-1 在吗"))

    assert outcome.reason == "failed"
    assert channel.sent == []


# --------------------------------------------------------------- 自然语言指令
def _pause_action(buyer_id: str = BUYER, reason: str = "管理员要求先停止") -> ProposedAction:
    return ProposedAction(kind=IntentKind.PAUSE, buyer_id=buyer_id, reason=reason)


async def test_nl_proposal_is_not_executed_until_confirmed(
    machine: SessionMachine, audit: InMemoryAuditLog
) -> None:
    parser = StubIntentParser([_pause_action()])
    dispatcher, _ = make_dispatcher(machine, audit, nl_enabled=True, parser=parser)

    proposed = await dispatcher.handle(event("帮我把 buyer-1 暂停一下", event_id="nl-1"))

    assert proposed.reason == "nl_proposed"
    assert proposed.reply is not None
    assert "确认" in proposed.reply
    assert "120s" in proposed.reply
    assert (await machine.get(BUYER)).state is SessionState.AUTO  # 未执行
    assert "qq.nl.proposed" in audit.events()

    confirmed = await dispatcher.handle(event("yes", event_id="nl-2"))

    assert confirmed.handled is True
    assert confirmed.reason == "ok"
    assert (await machine.get(BUYER)).state is SessionState.PAUSED
    assert "qq.nl.confirmed" in audit.events()
    assert parser.calls == ["帮我把 buyer-1 暂停一下"]


async def test_nl_cancel_does_nothing(
    machine: SessionMachine, audit: InMemoryAuditLog
) -> None:
    parser = StubIntentParser([_pause_action()])
    dispatcher, _ = make_dispatcher(machine, audit, nl_enabled=True, parser=parser)
    await dispatcher.handle(event("帮我把 buyer-1 暂停一下", event_id="nl-1"))

    outcome = await dispatcher.handle(event("取消", event_id="nl-2"))

    assert outcome.reason == "nl_cancelled"
    assert (await machine.get(BUYER)).state is SessionState.AUTO
    assert "qq.nl.cancelled" in audit.events()


async def test_nl_disabled_keeps_chat_silent(
    machine: SessionMachine, audit: InMemoryAuditLog
) -> None:
    parser = StubIntentParser([_pause_action()])
    dispatcher, client = make_dispatcher(machine, audit, nl_enabled=False, parser=parser)

    outcome = await dispatcher.handle(event("帮我把 buyer-1 暂停一下"))

    assert outcome.reason == "not_command"
    assert parser.calls == []
    assert client.sent_texts == []


async def test_non_admin_chat_is_not_parsed(
    machine: SessionMachine, audit: InMemoryAuditLog
) -> None:
    parser = StubIntentParser([_pause_action()])
    dispatcher, client = make_dispatcher(
        machine, audit, admins=("admin-1",), nl_enabled=True, parser=parser
    )

    outcome = await dispatcher.handle(
        event("帮我把 buyer-1 暂停一下", sender="stranger", event_id="nl-x")
    )

    assert outcome.reason == "not_command"
    assert parser.calls == []
    assert client.sent_texts == []  # 闲聊不告警
    assert audit.entries == []


async def test_nl_parser_error_is_reported_without_action(
    machine: SessionMachine, audit: InMemoryAuditLog
) -> None:
    parser = StubIntentParser([RuntimeError("llm timeout")])
    dispatcher, _ = make_dispatcher(machine, audit, nl_enabled=True, parser=parser)

    outcome = await dispatcher.handle(event("帮我把 buyer-1 暂停一下"))

    assert outcome.reason == "nl_failed"
    assert outcome.reply is not None
    assert "明确指令" in outcome.reply
    assert (await machine.get(BUYER)).state is SessionState.AUTO
    assert "qq.nl.failed" in audit.events()


async def test_nl_unrecognized_text_returns_usage(
    machine: SessionMachine, audit: InMemoryAuditLog
) -> None:
    parser = StubIntentParser([ProposedAction(IntentKind.NONE, reason="只是闲聊")])
    dispatcher, _ = make_dispatcher(machine, audit, nl_enabled=True, parser=parser)

    outcome = await dispatcher.handle(event("今天好热啊"))

    assert outcome.reason == "nl_none"
    assert outcome.reply is not None
    assert USAGE_TEXT in outcome.reply
    assert "qq.nl.none" in audit.events()


async def test_nl_proposal_expires(
    machine: SessionMachine, audit: InMemoryAuditLog
) -> None:
    clock = FakeClock()
    parser = StubIntentParser(
        [_pause_action(), ProposedAction(IntentKind.NONE, reason="没有新指令")]
    )
    dispatcher, _ = make_dispatcher(
        machine, audit, nl_enabled=True, parser=parser, clock=clock, confirm_ttl=30.0
    )
    await dispatcher.handle(event("帮我把 buyer-1 暂停一下", event_id="nl-1"))
    clock.advance(31.0)

    outcome = await dispatcher.handle(event("yes", event_id="nl-2"))

    # 过期提议作废，"yes" 被当作新消息重新解析 → NONE
    assert outcome.reason == "nl_none"
    assert (await machine.get(BUYER)).state is SessionState.AUTO
    assert len(parser.calls) == 2


async def test_nl_new_request_replaces_pending_proposal(
    machine: SessionMachine, audit: InMemoryAuditLog
) -> None:
    parser = StubIntentParser(
        [
            _pause_action(),
            ProposedAction(kind=IntentKind.STATUS, buyer_id=BUYER, reason="改为查询"),
        ]
    )
    dispatcher, _ = make_dispatcher(machine, audit, nl_enabled=True, parser=parser)
    await dispatcher.handle(event("帮我把 buyer-1 暂停一下", event_id="nl-1"))

    replaced = await dispatcher.handle(
        event("算了，先看看 buyer-1 什么状态", event_id="nl-2")
    )
    confirmed = await dispatcher.handle(event("yes", event_id="nl-3"))

    assert replaced.reason == "nl_proposed"
    assert "查询" in (replaced.reply or "")
    assert confirmed.handled is True
    assert confirmed.reply is not None
    assert "会话 buyer-1" in confirmed.reply
    assert (await machine.get(BUYER)).state is SessionState.AUTO  # 只查询，未改状态


async def test_nl_confirm_requires_same_sender(
    machine: SessionMachine, audit: InMemoryAuditLog
) -> None:
    parser = StubIntentParser(
        [_pause_action(), ProposedAction(IntentKind.NONE, reason="别人的话")]
    )
    dispatcher, _ = make_dispatcher(
        machine, audit, admins=("admin-1", "admin-2"), nl_enabled=True, parser=parser
    )
    await dispatcher.handle(event("帮我把 buyer-1 暂停一下", event_id="nl-1"))

    # 另一个管理员发 yes：他名下没有待确认提议，会被当成新消息解析
    outcome = await dispatcher.handle(
        event("yes", sender="admin-2", event_id="nl-2")
    )

    assert outcome.reason == "nl_none"
    assert (await machine.get(BUYER)).state is SessionState.AUTO


async def test_nl_confirm_executes_reply_with_content(
    machine: SessionMachine, audit: InMemoryAuditLog, channel: MockXianyuChannel
) -> None:
    parser = StubIntentParser(
        [
            ProposedAction(
                kind=IntentKind.REPLY,
                buyer_id=BUYER,
                content="亲，可以定制刻字，稍等",
                reason="管理员要求代发",
            )
        ]
    )
    dispatcher, _ = make_dispatcher(
        machine, audit, sender=channel, nl_enabled=True, parser=parser
    )

    proposed = await dispatcher.handle(
        event("帮我告诉 buyer-1 可以定制刻字", event_id="nl-1")
    )
    confirmed = await dispatcher.handle(event("yes", event_id="nl-2"))

    assert proposed.reason == "nl_proposed"
    assert confirmed.handled is True
    assert channel.sent == [(BUYER, "亲，可以定制刻字，稍等")]
    assert (await machine.get(BUYER)).state is SessionState.PAUSED
    command_entries = [entry for entry in audit.entries if entry.event == "qq.command"]
    assert command_entries[-1].extra["source"] == "natural_language"


# ----------------------------------------------------------------- 群内问答
async def test_chat_answers_admin_question(
    machine: SessionMachine, audit: InMemoryAuditLog
) -> None:
    responder = StubChatResponder(["建议先按商品详情说明回答。"])
    dispatcher, _ = make_dispatcher(
        machine, audit, chat_responder=responder, chat_enabled=True
    )

    outcome = await dispatcher.handle(event("这个商品能定制吗"))

    assert outcome.reason == "chat"
    assert outcome.reply == "建议先按商品详情说明回答。"
    assert responder.questions == ["这个商品能定制吗"]
    assert "qq.chat" in audit.events()
    # 群答疑不碰买家会话状态
    assert not [name for name in audit.events() if name.startswith("session.")]


async def test_chat_disabled_is_silent(
    machine: SessionMachine, audit: InMemoryAuditLog
) -> None:
    responder = StubChatResponder()
    dispatcher, client = make_dispatcher(
        machine, audit, chat_responder=responder, chat_enabled=False
    )

    outcome = await dispatcher.handle(event("这个商品能定制吗"))

    assert outcome.reason == "not_command"
    assert responder.questions == []
    assert client.sent_texts == []


async def test_chat_ignores_non_admin(
    machine: SessionMachine, audit: InMemoryAuditLog
) -> None:
    responder = StubChatResponder()
    dispatcher, _ = make_dispatcher(
        machine, audit, chat_responder=responder, chat_enabled=True
    )

    outcome = await dispatcher.handle(event("这个商品能定制吗", sender="stranger"))

    assert outcome.reason == "not_command"
    assert responder.questions == []


async def test_chat_per_sender_rate_limit(
    machine: SessionMachine, audit: InMemoryAuditLog
) -> None:
    clock = FakeClock()
    responder = StubChatResponder()
    dispatcher, _ = make_dispatcher(
        machine,
        audit,
        chat_responder=responder,
        chat_enabled=True,
        chat_min_interval=5.0,
        clock=clock,
    )

    first = await dispatcher.handle(event("问题一", event_id="c-1"))
    second = await dispatcher.handle(event("问题二", event_id="c-2"))

    assert first.reason == "chat"
    assert second.reason == "chat_rate_limited"
    assert responder.questions == ["问题一"]
    assert "rate_limited" in [entry.result for entry in audit.entries]


async def test_chat_group_rate_limit(
    machine: SessionMachine, audit: InMemoryAuditLog
) -> None:
    responder = StubChatResponder()
    dispatcher, _ = make_dispatcher(
        machine,
        audit,
        admins=("admin-1", "admin-2"),
        chat_responder=responder,
        chat_enabled=True,
        chat_min_interval=0.0,
        chat_group_per_minute=1,
    )

    first = await dispatcher.handle(event("问题一", event_id="g-1"))
    second = await dispatcher.handle(
        event("问题二", sender="admin-2", event_id="g-2")
    )

    assert first.reason == "chat"
    assert second.reason == "chat_rate_limited"
    assert responder.questions == ["问题一"]


async def test_chat_failure_returns_friendly_message(
    machine: SessionMachine, audit: InMemoryAuditLog
) -> None:
    responder = StubChatResponder([RuntimeError("llm timeout")])
    dispatcher, _ = make_dispatcher(
        machine, audit, chat_responder=responder, chat_enabled=True
    )

    outcome = await dispatcher.handle(event("这个商品能定制吗"))

    assert outcome.reason == "chat_failed"
    assert outcome.reply is not None
    assert "答不了" in outcome.reply
    assert audit.entries[-1].result == "error"


async def test_chat_falls_back_when_natural_language_is_none(
    machine: SessionMachine, audit: InMemoryAuditLog
) -> None:
    """同时开自然语言指令与问答时：解析不出动作 → 当普通提问回答。"""
    parser = StubIntentParser([ProposedAction(IntentKind.NONE, reason="不是操作")])
    responder = StubChatResponder(["这是答疑回答。"])
    dispatcher, _ = make_dispatcher(
        machine,
        audit,
        nl_enabled=True,
        parser=parser,
        chat_responder=responder,
        chat_enabled=True,
    )

    outcome = await dispatcher.handle(event("这个商品能定制吗"))

    assert outcome.reason == "chat"
    assert outcome.reply == "这是答疑回答。"
    assert parser.calls == ["这个商品能定制吗"]


# ------------------------------------------------------------------ copysend
def copy_event(
    text: str,
    *,
    images: tuple[tuple[str, int, int], ...] = (),
    sender: str = "admin-1",
    event_id: str = "copy-1",
) -> QQCommandEvent:
    return QQCommandEvent(
        event_type="GROUP_AT_MESSAGE_CREATE",
        event_id=event_id,
        sender_id=sender,
        group_openid="group-1",
        text=text,
        attachments=tuple(
            QQAttachment(url=url, width=width, height=height, content_type="image/png")
            for url, width, height in images
        ),
    )


async def test_copysend_forwards_text_verbatim_and_pauses(
    machine: SessionMachine, audit: InMemoryAuditLog
) -> None:
    sender = RecordingSender()
    dispatcher, _ = make_dispatcher(machine, audit, sender=sender)

    outcome = await dispatcher.handle(copy_event("copysend buyer-1 这个是效果图，你看看"))

    assert outcome.handled is True
    assert sender.texts == [(BUYER, "这个是效果图，你看看")]
    session = await machine.get(BUYER)
    assert session.state is SessionState.PAUSED
    assert session.pause_reason == "qq_human_copy"
    last = session.messages[-1]
    assert last.role.value == "human"
    assert last.text == "这个是效果图，你看看"
    assert "qq.copysend" in audit.events()
    copied = next(entry for entry in audit.entries if entry.event == "qq.copysend")
    assert copied.extra["has_text"] == "1"
    assert copied.extra["images_sent"] == "0"


async def test_copysend_forwards_images(
    machine: SessionMachine, audit: InMemoryAuditLog
) -> None:
    sender = RecordingSender()
    dispatcher, _ = make_dispatcher(machine, audit, sender=sender)

    outcome = await dispatcher.handle(
        copy_event(
            "copysend buyer-1 效果图",
            images=(
                ("https://cdn.example.com/a.png", 800, 600),
                ("https://cdn.example.com/b.png", 0, 0),
            ),
        )
    )

    assert outcome.handled is True
    assert sender.texts == [(BUYER, "效果图")]
    assert [url for _, url in sender.images] == [
        "https://cdn.example.com/a.png",
        "https://cdn.example.com/b.png",
    ]
    assert "图片：成功 2/2 张" in (outcome.reply or "")
    session = await machine.get(BUYER)
    assert session.state is SessionState.PAUSED


async def test_copysend_images_only(
    machine: SessionMachine, audit: InMemoryAuditLog
) -> None:
    sender = RecordingSender()
    dispatcher, _ = make_dispatcher(machine, audit, sender=sender)

    outcome = await dispatcher.handle(
        copy_event("copysend buyer-1", images=(("https://cdn.example.com/a.png", 10, 10),))
    )

    assert sender.texts == []
    assert len(sender.images) == 1
    session = await machine.get(BUYER)
    assert session.messages[-1].text == "[图片 x1]"
    assert "已原样转发" in (outcome.reply or "")


async def test_copysend_partial_image_failure_is_reported(
    machine: SessionMachine, audit: InMemoryAuditLog
) -> None:
    sender = RecordingSender(fail_images=True)
    dispatcher, _ = make_dispatcher(machine, audit, sender=sender)

    outcome = await dispatcher.handle(
        copy_event("copysend buyer-1 图", images=(("https://cdn.example.com/a.png", 10, 10),))
    )

    assert sender.texts == [(BUYER, "图")]
    assert "图片：成功 0/1 张" in (outcome.reply or "")
    assert "部分图片发送失败" in (outcome.reply or "")
    copied = next(entry for entry in audit.entries if entry.event == "qq.copysend")
    assert copied.extra["images_failed"] == "1"


async def test_copysend_without_text_or_image_fails(
    machine: SessionMachine, audit: InMemoryAuditLog
) -> None:
    sender = RecordingSender()
    dispatcher, _ = make_dispatcher(machine, audit, sender=sender)

    outcome = await dispatcher.handle(copy_event("copysend buyer-1"))

    assert outcome.reason == "failed"
    assert "需要文字或图片" in (outcome.reply or "")
    assert sender.texts == []
    assert (await machine.get(BUYER)).state is SessionState.AUTO


async def test_copysend_denied_for_non_admin(
    machine: SessionMachine, audit: InMemoryAuditLog
) -> None:
    sender = RecordingSender()
    dispatcher, _ = make_dispatcher(machine, audit, sender=sender)

    outcome = await dispatcher.handle(
        copy_event("copysend buyer-1 你好", sender="stranger")
    )

    assert outcome.reason == "not_admin"
    assert sender.texts == []
    assert "qq.command.denied" in audit.events()


async def test_copysend_on_closed_session_fails(
    machine: SessionMachine, audit: InMemoryAuditLog
) -> None:
    await machine.close(BUYER, actor="desktop", reason="manual")
    sender = RecordingSender()
    dispatcher, _ = make_dispatcher(machine, audit, sender=sender)

    outcome = await dispatcher.handle(copy_event("copysend buyer-1 你好"))

    assert outcome.reason == "failed"
    assert "会话已关闭" in (outcome.reply or "")
    assert sender.texts == []


async def test_exact_nickname_resolution_and_duplicate_guard(
    machine: SessionMachine, audit: InMemoryAuditLog
) -> None:
    await machine.record_inbound(
        InboundMessage(
            msg_id="m-nick-1",
            buyer_id="u-1001",
            buyer_nick="张三",
            text="你好在吗",
            item_id="item-1",
        )
    )
    sender = RecordingSender()
    dispatcher, _ = make_dispatcher(machine, audit, sender=sender)

    # 精确匹配昵称暂停并代发
    paused = await dispatcher.handle(event("pause 张三", event_id="evt-n1"))
    assert paused.handled is True
    assert "张三（u-1001）" in (paused.reply or "")
    assert (await machine.get("u-1001")).state is SessionState.PAUSED

    replied = await dispatcher.handle(event("reply 张三 可以定制的", event_id="evt-n2"))
    assert replied.handled is True
    assert sender.texts == [("u-1001", "可以定制的")]
    assert "resume 张三" in (replied.reply or "")

    # 未知中文昵称不建幽灵会话
    unknown = await dispatcher.handle(event("pause 不存在的人", event_id="evt-n3"))
    assert unknown.reason == "failed"
    assert "未找到闲鱼昵称为「不存在的人」" in (unknown.reply or "")
    assert all(s.buyer_id != "不存在的人" for s in await machine.list_sessions())

    # 出现重名买家时拒绝并列出候选 buyer_id
    await machine.record_inbound(
        InboundMessage(
            msg_id="m-nick-2",
            buyer_id="u-1002",
            buyer_nick="张三",
            text="另一个张三的消息",
        )
    )
    dup = await dispatcher.handle(event("status 张三", event_id="evt-n4"))
    assert dup.reason == "failed"
    assert "存在 2 个名为「张三」的买家" in (dup.reply or "")
    assert "u-1001" in (dup.reply or "")
    assert "u-1002" in (dup.reply or "")

    # 按具体 buyer_id 仍可精确操作
    ok = await dispatcher.handle(event("status u-1002", event_id="evt-n5"))
    assert ok.handled is True
    assert "张三（u-1002）" in (ok.reply or "")
