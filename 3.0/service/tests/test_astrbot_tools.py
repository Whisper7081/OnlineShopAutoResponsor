"""真实 LLMClientToolModel 适配器 + 6 个内置白名单工具 + 主链路闭环测试。"""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from agent.builtin_tools import build_builtin_tools
from agent.context import ItemTracker, SessionContextProvider
from agent.llm import ChatTurn, LLMError
from agent.llm_tool_model import LLMClientToolModel, parse_model_decision
from agent.rules import ReplyRules, build_system_prompt
from agent.tooling import READ_ONLY_TOOL_NAMES, WRITE_TOOL_NAMES, ControlledToolAgent
from core.audit import InMemoryAuditLog
from core.notify import CustomizationNotice, EscalationNotice
from items_kb import ItemKnowledgeStore
from learning.store import LearningStore
from main import create_app
from session.machine import SessionMachine
from session.models import SessionState
from session.store import InMemorySessionStore
from xianyu.protocol import InboundMessage, ItemInfo


class _SequenceLLM:
    def __init__(self, outputs: Sequence[str]) -> None:
        self._outputs = list(outputs)
        self.calls: list[tuple[str, list[ChatTurn]]] = []

    async def complete(self, *, system: str, turns: Sequence[ChatTurn]) -> str:
        idx = min(len(self.calls), len(self._outputs) - 1)
        self.calls.append((system, list(turns)))
        return self._outputs[idx]


class _FakeNotifier:
    def __init__(self) -> None:
        self.escalations: list[EscalationNotice] = []

    async def send_customization(self, notice: CustomizationNotice) -> None:
        return None

    async def send_escalation(self, notice: EscalationNotice) -> None:
        self.escalations.append(notice)

    async def send_alert(self, notice: Any) -> None:
        return None


def test_parse_model_decision_variants() -> None:
    d_tool = parse_model_decision(
        '```json\n{"action":"tool","tool_name":"get_item_knowledge",'
        '"arguments":{"item_id":"i-1"},"matched_rules":["价格说明"]}\n```'
    )
    assert d_tool.tool_call is not None
    assert d_tool.tool_call.name == "get_item_knowledge"
    assert d_tool.tool_call.arguments == {"item_id": "i-1"}
    assert d_tool.matched_rules == ("价格说明",)

    d_reply = parse_model_decision('{"action":"reply","reply":"价格已经是实价了，不接受议价哦。"}')
    assert d_reply.tool_call is None
    assert d_reply.reply == "价格已经是实价了，不接受议价哦。"

    # 非 JSON 纯文本平滑降级为直接回复
    d_plain = parse_model_decision("亲，这款有现货的。")
    assert d_plain.reply == "亲，这款有现货的。"

    # 损坏 JSON 显式抛 LLMError 交上层转人工
    with pytest.raises(LLMError):
        parse_model_decision('{"action": "tool", broken')


@pytest.mark.asyncio
async def test_all_six_builtin_tools_and_llm_tool_model(tmp_path: Path) -> None:
    audit = InMemoryAuditLog()
    session_store = InMemorySessionStore()
    machine = SessionMachine(session_store, audit)
    items_kb = ItemKnowledgeStore(tmp_path / "items")
    items_kb.upsert_snapshot(
        ItemInfo(item_id="item-1", title="手工皮具钱包", price="199", condition="全新")
    )
    items_kb.save_knowledge("item-1", notes="支持免费刻字，3天内发出需人工确认", aliases=["钱包"])
    learning_store = LearningStore(tmp_path / "learning")
    tracker = ItemTracker()
    tracker.remember("b-1", "item-1")
    await machine.record_inbound(
        InboundMessage(
            msg_id="m-0",
            buyer_id="b-1",
            buyer_nick="小李",
            text="你好 13800138000",
            item_id="item-1",
        )
    )
    ctx_provider = SessionContextProvider(store=session_store, tracker=tracker)
    notifier = _FakeNotifier()
    rules = ReplyRules(
        text="## 价格规则\n价格已经是实价了，不接受议价哦。\n\n## 定制说明\n定制需确认。",
        sha256="abc",
        path=tmp_path / "reply-rules.md",
        loaded_at="2026-12-25T00:00:00+00:00",
    )
    drafts: list[dict[str, Any]] = []

    async def _on_draft(d: dict[str, Any]) -> None:
        drafts.append(d)

    tools = build_builtin_tools(
        get_rules=lambda: rules,
        machine=machine,
        items_kb=items_kb,
        buyer_context=ctx_provider,
        learning_store=learning_store,
        notifier=notifier,
        on_order_draft=_on_draft,
    )
    names = {t.spec.name for t in tools}
    assert names == set(READ_ONLY_TOOL_NAMES) | set(WRITE_TOOL_NAMES)

    # 依次调用 5 个工具后回复
    llm = _SequenceLLM(
        [
            json.dumps(
                {
                    "action": "tool",
                    "tool_name": "get_item_knowledge",
                    "arguments": {"item_id": "item-1"},
                    "matched_rules": ["价格规则"],
                },
                ensure_ascii=False,
            ),
            json.dumps(
                {"action": "tool", "tool_name": "get_buyer_context", "arguments": {}},
                ensure_ascii=False,
            ),
            json.dumps(
                {
                    "action": "tool",
                    "tool_name": "search_reply_rules",
                    "arguments": {"query": "实价"},
                },
                ensure_ascii=False,
            ),
            json.dumps(
                {
                    "action": "tool",
                    "tool_name": "save_customer_note",
                    "arguments": {"text": "买家要黑色款 电话13800138000"},
                },
                ensure_ascii=False,
            ),
            json.dumps(
                {
                    "action": "tool",
                    "tool_name": "extract_order_draft",
                    "arguments": {"item_id": "item-1", "specs": "黑色", "quantity": "2"},
                },
                ensure_ascii=False,
            ),
            json.dumps(
                {
                    "action": "reply",
                    "reply": "价格已经是实价了，不接受议价哦。",
                    "matched_rules": ["价格规则"],
                },
                ensure_ascii=False,
            ),
        ]
    )
    agent = ControlledToolAgent(
        model=LLMClientToolModel(llm),
        base_system_prompt=build_system_prompt(rules),
        tools=tools,
        audit=audit,
        max_steps=6,
    )
    res = await agent.run(
        umo="xianyu_default:buyer:b-1",
        event_id="evt-all",
        buyer_id="b-1",
        user_text="我要两个黑色钱包能便宜点吗",
    )
    assert res.escalated is False
    assert res.reply == "价格已经是实价了，不接受议价哦。"
    assert len(res.trace.steps) == 6
    assert len(drafts) == 1 and drafts[0]["quantity"] == "2"

    # 验证学习档案已脱敏落盘
    profiles = learning_store.load_profiles()
    assert "b-1" in profiles
    assert all("13800138000" not in pt for pt in profiles["b-1"].key_points)
    assert any(o.kind == "order_draft" for o in profiles["b-1"].orders)
    assert audit.events().count("agent.tool.write") == 2

    # 单独验证 request_human_takeover 自动 pause + 触发捞人通知 + 写审计
    esc_llm = _SequenceLLM(
        [
            json.dumps(
                {
                    "action": "tool",
                    "tool_name": "request_human_takeover",
                    "arguments": {"reason": "大额团购议价"},
                },
                ensure_ascii=False,
            )
        ]
    )
    esc_agent = ControlledToolAgent(
        model=LLMClientToolModel(esc_llm),
        base_system_prompt=build_system_prompt(rules),
        tools=tools,
        audit=audit,
        max_steps=2,
    )
    esc_res = await esc_agent.run(
        umo="xianyu_default:buyer:b-1",
        event_id="evt-esc",
        buyer_id="b-1",
        user_text="100个批发价多少",
    )
    assert esc_res.escalated is True
    session = await machine.get("b-1")
    assert session.state is SessionState.PAUSED
    assert len(notifier.escalations) == 1


def test_support_agent_with_tool_calling_enabled_e2e(settings_factory) -> None:
    llm = _SequenceLLM(
        [
            json.dumps(
                {
                    "action": "tool",
                    "tool_name": "search_reply_rules",
                    "arguments": {"query": "议价"},
                    "matched_rules": ["实价规则"],
                },
                ensure_ascii=False,
            ),
            json.dumps(
                {
                    "action": "reply",
                    "reply": "价格已经是实价了，不接受议价哦。",
                    "matched_rules": ["实价规则"],
                },
                ensure_ascii=False,
            ),
        ]
    )
    settings = settings_factory(agent_tool_calling_enabled=True, agent_tool_max_steps=4)
    app = create_app(settings=settings, llm=llm)
    with TestClient(app) as client:
        res = client.post(
            "/api/simulate/inbound",
            json={"msg_id": "m-tc-1", "buyer_id": "buyer-tc", "text": "能便宜吗"},
        )
        assert res.status_code == 200
        assert res.json()["status"] == "replied"
        assert res.json()["reply"] == "价格已经是实价了，不接受议价哦。"

        traces = client.get("/api/sessions/xianyu_default%3Abuyer%3Abuyer-tc/traces").json()
        assert traces["count"] == 1
        trace = traces["traces"][0]
        assert trace["matched_rules"] == ["实价规则"]
        assert [s["tool_name"] for s in trace["steps"]] == ["search_reply_rules", ""]
        assert [s["kind"] for s in trace["steps"]] == ["tool_call", "final_reply"]

        # 规则热重载不报错且同步刷新 tool_agent
        reload_res = client.post("/api/rules/reload")
        assert reload_res.status_code == 200
