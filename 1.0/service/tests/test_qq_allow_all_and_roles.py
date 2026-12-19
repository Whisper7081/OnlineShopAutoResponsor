"""回归测试：QQ 免白名单开关与 LLM 多轮角色映射（buyer=user / agent,human=assistant）。"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

import pytest

from agent.llm import ChatTurn
from agent.rules import ReplyRules
from config import Settings
from core.audit import InMemoryAuditLog
from pipeline import SupportAgent
from qq.dispatcher import CommandDispatcher
from qq.events import QQCommandEvent
from session.machine import SessionMachine
from session.store import InMemorySessionStore
from xianyu.mock import MockXianyuChannel
from xianyu.protocol import InboundMessage


class _RecordingLLM:
    def __init__(self) -> None:
        self.calls: list[list[ChatTurn]] = []

    async def complete(self, *, system: str, turns: Sequence[ChatTurn]) -> str:
        self.calls.append(list(turns))
        return "好的，支持标准尺寸定制。"


@pytest.mark.asyncio
async def test_dispatcher_allow_all_members_permits_any_sender() -> None:
    machine = SessionMachine(InMemorySessionStore(), InMemoryAuditLog())
    dispatcher = CommandDispatcher(
        machine=machine,
        admin_ids=frozenset(),
        allow_all_members=True,
        audit=InMemoryAuditLog(),
    )
    event = QQCommandEvent(
        event_id="evt-allow-all-1",
        event_type="GROUP_AT_MESSAGE_CREATE",
        group_openid="group-1",
        sender_id="random-member-openid",
        text="/pause buyer-1",
    )
    outcome = await dispatcher.handle(event)
    assert outcome.handled is True
    assert outcome.reply is not None
    assert "已暂停" in outcome.reply


@pytest.mark.asyncio
async def test_pipeline_maps_buyer_to_user_and_agent_human_to_assistant() -> None:
    audit = InMemoryAuditLog()
    store = InMemorySessionStore()
    machine = SessionMachine(store, audit)
    channel = MockXianyuChannel()
    await channel.connect()
    llm = _RecordingLLM()
    rules = ReplyRules(
        text="# 规则\n礼貌回复。",
        sha256="sha-test",
        path=Path("test.md"),
        loaded_at="2026-12-15T00:00:00Z",
    )
    settings = Settings(llm_api_key="sk-test", humanlike_typing_enabled=False)

    agent = SupportAgent(
        channel=channel,
        store=store,
        machine=machine,
        llm=llm,
        rules=rules,
        audit=audit,
        settings=settings,
    )
    # 第 1 轮：买家提问 -> Agent 自动回复
    await agent.handle(
        InboundMessage(msg_id="m0", buyer_id="b1", buyer_nick="买家", text="有货吗")
    )
    # 真人介入回复
    await machine.record_human_reply("b1", "今天发顺丰", actor="admin")
    # 第 2 轮：买家继续提问
    await agent.handle(
        InboundMessage(msg_id="m1", buyer_id="b1", buyer_nick="买家", text="多久能到")
    )

    assert len(llm.calls) == 2
    turns = llm.calls[1]
    role_by_text = {turn.content: turn.role for turn in turns}
    assert role_by_text["买家：有货吗"] == "user"
    assert role_by_text["客服(自动)：好的，支持标准尺寸定制。"] == "assistant"
    assert role_by_text["客服(真人)：今天发顺丰"] == "assistant"
    assert role_by_text["买家：多久能到"] == "user"
