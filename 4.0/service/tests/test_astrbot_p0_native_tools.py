"""AstrBot P0-3：原生 OpenAI `tools`/`tool_calls`、并行只读执行与自动降级离线测试。"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Mapping, Sequence
from typing import Any

import httpx
import pytest

from agent.llm import (
    HttpLLMClient,
    LLMError,
    LLMToolsUnsupportedError,
    ToolCompletion,
)
from agent.llm_tool_model import LLMClientToolModel, tool_spec_to_openai
from agent.providers import ProviderRegistry, ProviderSpec
from agent.tooling import (
    ControlledToolAgent,
    FunctionTool,
    ModelStepDecision,
    make_takeover_tool,
)
from core.agent import ToolAccess, ToolCall, ToolResult, ToolSpec
from core.audit import InMemoryAuditLog


@pytest.mark.asyncio
async def test_http_llm_complete_with_tools_parse_and_errors() -> None:
    seen_payloads: list[dict[str, Any]] = []
    responses: list[httpx.Response] = [
        httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": None,
                            "tool_calls": [
                                {
                                    "id": "call_a",
                                    "type": "function",
                                    "function": {
                                        "name": "get_item_knowledge",
                                        "arguments": '{"item_id":"item-1"}',
                                    },
                                },
                                {
                                    "id": "call_b",
                                    "type": "function",
                                    "function": {
                                        "name": "search_reply_rules",
                                        "arguments": '{"query":"价格"}',
                                    },
                                },
                            ],
                        }
                    }
                ]
            },
        ),
        httpx.Response(
            200,
            json={"choices": [{"message": {"role": "assistant", "content": "实价哦，亲"}}]},
        ),
        httpx.Response(400, json={"error": {"message": "tools is not supported for this model"}}),
        httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "tool_calls": [
                                {
                                    "id": "call_bad",
                                    "type": "function",
                                    "function": {"name": "foo", "arguments": "{bad-json"},
                                }
                            ]
                        }
                    }
                ]
            },
        ),
    ]

    def _handler(request: httpx.Request) -> httpx.Response:
        seen_payloads.append(json.loads(request.content.decode("utf-8")))
        return responses.pop(0)

    client = HttpLLMClient(
        api_key="k",
        base_url="https://mock.llm/v1",
        model="m",
        transport=httpx.MockTransport(_handler),
    )
    tool_schema = [
        tool_spec_to_openai(
            ToolSpec(
                name="get_item_knowledge",
                description="查商品",
                parameters={"item_id": {"type": "string"}},
            )
        )
    ]

    res_calls = await client.complete_with_tools(
        system="sys",
        messages=[{"role": "user", "content": "多少钱"}],
        tools=tool_schema,
    )
    assert seen_payloads[0]["tool_choice"] == "auto"
    assert seen_payloads[0]["tools"] == tool_schema
    assert len(res_calls.tool_calls) == 2
    assert res_calls.tool_calls[0].call_id == "call_a"
    assert res_calls.tool_calls[0].arguments == {"item_id": "item-1"}
    assert res_calls.tool_calls[1].name == "search_reply_rules"

    res_text = await client.complete_with_tools(
        system="sys",
        messages=[{"role": "user", "content": "hi"}],
        tools=tool_schema,
    )
    assert res_text.tool_calls == ()
    assert res_text.content == "实价哦，亲"

    with pytest.raises(LLMToolsUnsupportedError):
        await client.complete_with_tools(
            system="sys",
            messages=[{"role": "user", "content": "hi"}],
            tools=tool_schema,
        )

    with pytest.raises(LLMError, match="arguments"):
        await client.complete_with_tools(
            system="sys",
            messages=[{"role": "user", "content": "hi"}],
            tools=tool_schema,
        )

    await client.aclose()


@pytest.mark.asyncio
async def test_provider_registry_complete_with_tools_failover_and_unsupported() -> None:
    from pydantic import SecretStr

    audit = InMemoryAuditLog()
    specs = [
        ProviderSpec(name="p1", base_url="https://p1/v1", model="m1", api_key=SecretStr("k1")),
        ProviderSpec(name="p2", base_url="https://p2/v1", model="m2", api_key=SecretStr("k2")),
    ]

    class _FakeCapable:
        def __init__(self, exc: Exception | None = None, content: str = "ok") -> None:
            self._exc = exc
            self._content = content

        async def complete(self, *, system: str, turns: Any) -> str:
            return self._content

        async def complete_with_tools(
            self,
            *,
            system: str,
            messages: Sequence[Mapping[str, Any]],
            tools: Sequence[Mapping[str, Any]],
        ) -> ToolCompletion:
            if self._exc is not None:
                raise self._exc
            return ToolCompletion(content=self._content)

    # 1. p1 报普通异常 -> failover 到 p2 成功
    reg_failover = ProviderRegistry(
        specs,
        factory=lambda s: _FakeCapable(exc=RuntimeError("500")) if s.name == "p1" else _FakeCapable(
            content="from-p2"
        ),
        audit=audit,
    )
    out = await reg_failover.complete_with_tools(
        system="sys", messages=[{"role": "user", "content": "hi"}], tools=[]
    )
    assert out.content == "from-p2"
    assert "llm.failover" in audit.events()

    # 2. 全部供应商不支持 tools -> 向上抛 LLMToolsUnsupportedError
    reg_unsup = ProviderRegistry(
        specs,
        factory=lambda _s: _FakeCapable(exc=LLMToolsUnsupportedError("no tools")),
        audit=InMemoryAuditLog(),
    )
    with pytest.raises(LLMToolsUnsupportedError):
        await reg_unsup.complete_with_tools(
            system="sys", messages=[{"role": "user", "content": "hi"}], tools=[]
        )


@pytest.mark.asyncio
async def test_llm_tool_model_native_roundtrip_and_auto_fallback() -> None:
    # A. 原生 FC 两步闭环（含并行 2 个只读工具）
    seen_reqs: list[dict[str, Any]] = []
    step_responses = [
        httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": None,
                            "tool_calls": [
                                {
                                    "id": "c1",
                                    "type": "function",
                                    "function": {"name": "get_item_knowledge", "arguments": "{}"},
                                },
                                {
                                    "id": "c2",
                                    "type": "function",
                                    "function": {"name": "search_reply_rules", "arguments": "{}"},
                                },
                            ],
                        }
                    }
                ]
            },
        ),
        httpx.Response(
            200,
            json={"choices": [{"message": {"role": "assistant", "content": "亲，实价不议价哦。"}}]},
        ),
    ]

    def _native_handler(request: httpx.Request) -> httpx.Response:
        seen_reqs.append(json.loads(request.content.decode("utf-8")))
        return step_responses.pop(0)

    http_llm = HttpLLMClient(
        api_key="k",
        base_url="https://mock.llm/v1",
        model="m",
        transport=httpx.MockTransport(_native_handler),
    )

    async def _read_item(_args: Mapping[str, Any], _u: str, _b: str) -> ToolResult:
        return ToolResult(ok=True, output="价格199")

    async def _read_rule(_args: Mapping[str, Any], _u: str, _b: str) -> ToolResult:
        return ToolResult(ok=True, output="不议价")

    tools = (
        FunctionTool(
            ToolSpec(name="get_item_knowledge", description="查商品", access=ToolAccess.READ),
            _read_item,
        ),
        FunctionTool(
            ToolSpec(name="search_reply_rules", description="查规则", access=ToolAccess.READ),
            _read_rule,
        ),
    )
    agent = ControlledToolAgent(
        model=LLMClientToolModel(http_llm),
        base_system_prompt="[规则]",
        tools=tools,
    )
    result = await agent.run(
        umo="xianyu_default:buyer:b1",
        event_id="e1",
        buyer_id="b1",
        user_text="便宜点",
    )
    assert result.reply == "亲，实价不议价哦。"
    assert len(seen_reqs) == 2
    second_msgs = seen_reqs[1]["messages"]
    assert any(m.get("role") == "assistant" and m.get("tool_calls") for m in second_msgs)
    tool_msgs = [m for m in second_msgs if m.get("role") == "tool"]
    assert [m["tool_call_id"] for m in tool_msgs] == ["c1", "c2"]
    await http_llm.aclose()

    # B. 遇 LLMToolsUnsupportedError 自动降级 Prompt JSON，后续不再发 tools
    fb_reqs: list[dict[str, Any]] = []

    def _fallback_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        fb_reqs.append(body)
        if "tools" in body:
            return httpx.Response(400, json={"error": {"message": "unsupported tools"}})
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": '{"action":"reply","reply":"已回退回复"}',
                        }
                    }
                ]
            },
        )

    fb_llm = HttpLLMClient(
        api_key="k",
        base_url="https://mock.llm/v1",
        model="m",
        transport=httpx.MockTransport(_fallback_handler),
    )
    fb_model = LLMClientToolModel(fb_llm)
    d1 = await fb_model.next_step(
        system="sys",
        messages=[{"role": "user", "content": "hi"}],
        tools=[spec.spec for spec in tools],
        step=1,
    )
    assert d1.reply == "已回退回复"
    assert fb_model.using_native_tools is False
    d2 = await fb_model.next_step(
        system="sys",
        messages=[{"role": "user", "content": "hi2"}],
        tools=[spec.spec for spec in tools],
        step=2,
    )
    assert d2.reply == "已回退回复"
    # 共 3 次 HTTP：第 1 次带 tools 被 400，第 2 次降级无 tools，第 3 次直接无 tools
    assert ["tools" in r for r in fb_reqs] == [True, False, False]
    await fb_llm.aclose()


@pytest.mark.asyncio
async def test_controlled_agent_parallel_reads_and_serial_write_short_circuit() -> None:
    # 1. 两个只读工具并行执行且轨迹保持原顺序
    entered = asyncio.Event()
    in_flight = 0
    max_in_flight = 0

    async def _slow_read(label: str) -> ToolResult:
        nonlocal in_flight, max_in_flight
        in_flight += 1
        max_in_flight = max(max_in_flight, in_flight)
        if in_flight == 2:
            entered.set()
        await asyncio.wait_for(entered.wait(), timeout=1.0)
        in_flight -= 1
        return ToolResult(ok=True, output=label, summary=label)

    r1 = FunctionTool(
        ToolSpec(name="read_a", description="a", access=ToolAccess.READ),
        lambda _a, _u, _b: _slow_read("A"),
    )
    r2 = FunctionTool(
        ToolSpec(name="read_b", description="b", access=ToolAccess.READ),
        lambda _a, _u, _b: _slow_read("B"),
    )

    class _ParallelModel:
        def __init__(self) -> None:
            self.step = 0

        async def next_step(
            self,
            *,
            system: str,
            messages: Sequence[Mapping[str, Any]],
            tools: Sequence[ToolSpec],
            step: int,
        ) -> ModelStepDecision:
            self.step += 1
            if self.step == 1:
                calls = (
                    ToolCall(name="read_a", arguments={}, call_id="pa"),
                    ToolCall(name="read_b", arguments={}, call_id="pb"),
                )
                return ModelStepDecision(tool_call=calls[0], tool_calls=calls)
            return ModelStepDecision(reply="并行完成")

    agent_par = ControlledToolAgent(
        model=_ParallelModel(),
        base_system_prompt="[规则]",
        tools=(r1, r2),
    )
    out_par = await agent_par.run(
        umo="xianyu_default:buyer:bp", event_id="ep", buyer_id="bp", user_text="q"
    )
    assert out_par.reply == "并行完成"
    assert max_in_flight == 2
    assert [s.tool_name for s in out_par.trace.steps if s.kind == "tool_call"] == [
        "read_a",
        "read_b",
    ]

    # 2. 含 WRITE 工具时串行执行，takeover 触发后立即中断不执行后续工具
    after_called = False

    async def _takeover_cb(_u: str, _b: str, _r: str) -> None:
        return None

    async def _after(_a: Mapping[str, Any], _u: str, _b: str) -> ToolResult:
        nonlocal after_called
        after_called = True
        return ToolResult(ok=True, output="should not run")

    takeover_tool = make_takeover_tool(_takeover_cb)
    after_tool = FunctionTool(
        ToolSpec(name="after_tool", description="x", access=ToolAccess.READ),
        _after,
    )

    class _MixedModel:
        async def next_step(self, **_kwargs: Any) -> ModelStepDecision:
            calls = (
                ToolCall(name="request_human_takeover", arguments={"reason": "议价"}, call_id="w1"),
                ToolCall(name="after_tool", arguments={}, call_id="r1"),
            )
            return ModelStepDecision(tool_call=calls[0], tool_calls=calls)

    audit = InMemoryAuditLog()
    agent_mix = ControlledToolAgent(
        model=_MixedModel(),
        base_system_prompt="[规则]",
        tools=(takeover_tool, after_tool),
        audit=audit,
    )
    out_mix = await agent_mix.run(
        umo="xianyu_default:buyer:bm", event_id="em", buyer_id="bm", user_text="砍价"
    )
    assert out_mix.escalated is True
    assert after_called is False
    assert "agent.tool.write" in audit.events()
