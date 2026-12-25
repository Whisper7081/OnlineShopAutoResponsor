"""AstrBot P1-3：按 UMO 绑定 Persona 人设管理与长对话自动摘要压缩离线测试。"""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

import pytest
from fastapi.testclient import TestClient

from agent.llm import ChatTurn
from agent.persona import (
    PersonaConfigError,
    PersonaRegistry,
    PersonaSpec,
    load_persona_specs,
)
from agent.tooling import ControlledToolAgent, ModelStepDecision
from main import create_app
from session.models import BuyerSession, ChatMessage, ChatRole
from tests.fakes import FakeLLM


def test_persona_registry_longest_prefix_and_validation() -> None:
    assert load_persona_specs("") == []
    raw = json.dumps(
        [
            {
                "persona_id": "vip_support",
                "name": "VIP 专员",
                "prompt_appendix": "## VIP 人设\n语气更热情细致。",
                "umo_prefixes": ["xianyu_default:buyer:vip-"],
            },
            {
                "persona_id": "internal_ops",
                "name": "覆盖运营助手",
                "prompt_appendix": "## 自定义运营\n只输出关键结论。",
                "umo_prefixes": ["qq_default:"],
            },
        ],
        ensure_ascii=False,
    )
    registry = PersonaRegistry(load_persona_specs(raw))

    assert registry.resolve("xianyu_default:buyer:normal-1").persona_id == "default_support"
    assert registry.resolve("xianyu_default:buyer:vip-99").persona_id == "vip_support"
    assert registry.resolve("qq_default:group:g1").persona_id == "internal_ops"

    composed = registry.compose_system_prompt(
        "[公共红线]", umo="xianyu_default:buyer:vip-99"
    )
    assert composed.startswith("[公共红线]")
    assert "## VIP 人设" in composed

    for bad in (
        "{bad",
        "{}",
        json.dumps([{"persona_id": "", "name": "x"}]),
        json.dumps(
            [
                {"persona_id": "a", "name": "1"},
                {"persona_id": "a", "name": "2"},
            ]
        ),
        json.dumps([{"persona_id": "a", "name": "1", "umo_prefixes": "not-list"}]),
    ):
        with pytest.raises(PersonaConfigError):
            load_persona_specs(bad)


def test_buyer_session_overflow_compresses_summary_and_redacts() -> None:
    session = BuyerSession(buyer_id="b-1")
    session.append(ChatMessage(role=ChatRole.BUYER, text="要黑色款 电话 13812345678"), limit=2)
    session.append(ChatMessage(role=ChatRole.AGENT, text="好的，帮您记录"), limit=2)
    session.append(ChatMessage(role=ChatRole.BUYER, text="需要刻字吗"), limit=2)

    assert len(session.messages) == 2
    assert "买家: 要黑色款 电话 138****78" in session.summary
    assert "13812345678" not in session.summary

    # JSON 序列化往返 + 老数据缺失 summary 兼容
    dumped = session.to_json_dict()
    restored = BuyerSession.from_json_dict(dumped)
    assert restored.summary == session.summary

    dumped.pop("summary")
    legacy = BuyerSession.from_json_dict(dumped)
    assert legacy.summary == ""


def test_support_agent_injects_summary_and_custom_persona(settings_factory) -> None:
    seen: list[tuple[str, list[ChatTurn]]] = []

    class _SpyLLM:
        async def complete(self, *, system: str, turns: Sequence[ChatTurn]) -> str:
            seen.append((system, list(turns)))
            return "好的，已了解。"

    personas_json = json.dumps(
        [
            {
                "persona_id": "shop_vip",
                "name": "VIP 客服",
                "prompt_appendix": "## 专属人设\n称呼买家为贵宾。",
                "umo_prefixes": ["xianyu_default:buyer:vip-"],
            }
        ],
        ensure_ascii=False,
    )
    app = create_app(
        settings=settings_factory(
            session_history_limit=2,
            agent_personas_json=personas_json,
        ),
        llm=_SpyLLM(),
    )
    with TestClient(app) as client:
        for idx, text in enumerate(
            ("我要深棕色头层牛皮", "尺寸要大号", "刻字选楷体"), start=1
        ):
            res = client.post(
                "/api/simulate/inbound",
                json={
                    "msg_id": f"sum-{idx}",
                    "buyer_id": "vip-1",
                    "text": text,
                },
            )
            assert res.status_code == 200

        last_system, last_turns = seen[-1]
        assert "## 专属人设" in last_system
        assert any(
            "[历史对话摘要]" in t.content and "深棕色头层牛皮" in t.content
            for t in last_turns
        )


@pytest.mark.asyncio
async def test_controlled_tool_agent_applies_persona_by_umo() -> None:
    seen_systems: list[str] = []

    class _SpyModel:
        async def next_step(self, *, system: str, **_kwargs: Any) -> ModelStepDecision:
            seen_systems.append(system)
            return ModelStepDecision(reply="ok")

    registry = PersonaRegistry(
        [
            PersonaSpec(
                persona_id="ops",
                name="运营",
                prompt_appendix="## OPS人设",
                umo_prefixes=("qq_default:",),
            )
        ]
    )
    agent = ControlledToolAgent(
        model=_SpyModel(),
        base_system_prompt="[底座]",
        persona_registry=registry,
    )
    await agent.run(
        umo="qq_default:group:g1", event_id="e1", buyer_id="u1", user_text="查"
    )
    await agent.run(
        umo="xianyu_default:buyer:b1", event_id="e2", buyer_id="b1", user_text="查"
    )
    assert "## OPS人设" in seen_systems[0]
    assert "## OPS人设" not in seen_systems[1]


def test_fastapi_personas_endpoint(settings_factory) -> None:
    personas_json = json.dumps(
        [
            {
                "persona_id": "custom_one",
                "name": "自定义人设",
                "prompt_appendix": "保持礼貌",
                "umo_prefixes": ["xianyu_default:"],
            }
        ],
        ensure_ascii=False,
    )
    app = create_app(
        settings=settings_factory(agent_personas_json=personas_json),
        llm=FakeLLM(["ok"]),
    )
    with TestClient(app) as client:
        res = client.get("/api/personas")
        assert res.status_code == 200
        body = res.json()
        ids = {p["persona_id"] for p in body["personas"]}
        assert body["count"] == len(body["personas"])
        assert {"default_support", "internal_ops", "custom_one"}.issubset(ids)
