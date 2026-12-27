"""AstrBot 阶段 1（后端最小闭环）离线单元测试。

覆盖：
- ChannelEvent.umo / format_umo / parse_umo
- AdapterManager 实例注册、启停、健康、Schema 汇总、按 umo 出站
- ControlledToolAgent 白名单工具、未注册工具拒绝、写工具必审计、转人工、超步数兜底
- UnifiedPipeline 5 步硬顺序：幂等 / 白名单 / 限流 / paused / 指令优先 / Agent / 护栏 / 轨迹
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

import pytest

from agent.guard import check_reply
from agent.tooling import (
    ControlledToolAgent,
    FunctionTool,
    ModelStepDecision,
    make_takeover_tool,
)
from core.adapters import (
    AdapterHealth,
    AdapterManager,
    AdapterNotFoundError,
    AdapterSendError,
    ConfigFieldSchema,
)
from core.agent import (
    InMemoryTraceStore,
    ToolAccess,
    ToolCall,
    ToolResult,
    ToolSpec,
)
from core.audit import InMemoryAuditLog
from core.channel import ChannelEvent, format_umo, parse_umo
from core.commands import Command
from core.unified_pipeline import UnifiedPipeline, UnifiedStatus


class MockAdapter:
    def __init__(self, instance_id: str, channel: str = "xianyu") -> None:
        self._instance_id = instance_id
        self._channel = channel
        self.running = False
        self.sent: list[tuple[str, str, str]] = []

    @property
    def instance_id(self) -> str:
        return self._instance_id

    @property
    def channel(self) -> str:
        return self._channel

    async def start(self) -> None:
        self.running = True

    async def stop(self) -> None:
        self.running = False

    def health(self) -> AdapterHealth:
        return AdapterHealth(
            instance_id=self._instance_id,
            channel=self._channel,
            running=self.running,
            healthy=self.running,
            detail="mock ok",
        )

    async def send_to(self, target_id: str, text: str, *, target_type: str = "") -> None:
        self.sent.append((target_type, target_id, text))

    def config_schema(self) -> tuple[ConfigFieldSchema, ...]:
        return (
            ConfigFieldSchema(key="TOKEN", label="密钥", field_type="string", is_secret=True),
            ConfigFieldSchema(key="ENABLED", label="启用", field_type="boolean", default=True),
        )


class FakeToolModel:
    def __init__(self, decisions: Sequence[ModelStepDecision]) -> None:
        self._decisions = list(decisions)
        self.calls = 0

    async def next_step(
        self,
        *,
        system: str,
        messages: Sequence[dict[str, str]],
        tools: Sequence[ToolSpec],
        step: int,
    ) -> ModelStepDecision:
        assert "客服规则" in system
        idx = min(self.calls, len(self._decisions) - 1)
        self.calls += 1
        return self._decisions[idx]


def test_umo_format_parse_and_event_property() -> None:
    umo = format_umo("xianyu_shop1", "buyer", "b-123")
    assert umo == "xianyu_shop1:buyer:b-123"
    assert parse_umo(umo) == ("xianyu_shop1", "buyer", "b-123")

    ev = ChannelEvent(
        channel="xianyu",
        event_id="e-1",
        conversation_id="buyer-9",
        sender_id="buyer-9",
        text="在吗",
        is_group=False,
        instance_id="xianyu_shop1",
    )
    assert ev.umo == "xianyu_shop1:buyer:buyer-9"

    ev_default = ChannelEvent(
        channel="qq",
        event_id="e-2",
        conversation_id="grp-1",
        sender_id="u-1",
        text="status buyer-9",
    )
    assert ev_default.umo == "qq:group:grp-1"

    with pytest.raises(ValueError):
        parse_umo("invalid")


@pytest.mark.asyncio
async def test_adapter_manager_lifecycle_schema_and_send_by_umo() -> None:
    audit = InMemoryAuditLog()
    mgr = AdapterManager(audit=audit)
    adapter = MockAdapter("xianyu_shop1", "xianyu")
    mgr.register(adapter)

    with pytest.raises(AdapterSendError):
        await mgr.send_by_umo("xianyu_shop1:buyer:b-1", "未启动不能发")

    await mgr.start_adapter("xianyu_shop1")
    await mgr.send_by_umo("xianyu_shop1:buyer:b-1", "你好")
    assert adapter.sent == [("buyer", "b-1", "你好")]

    report = mgr.health_report()
    assert len(report) == 1 and report[0].healthy is True

    schemas = mgr.config_schemas()
    assert schemas["xianyu_shop1"][0]["is_secret"] is True

    with pytest.raises(AdapterNotFoundError):
        await mgr.send_by_umo("unknown:buyer:b-1", "x")

    await mgr.stop_all()
    assert adapter.running is False
    assert "adapter.start" in audit.events()
    assert "adapter.send" in audit.events()
    assert "adapter.stop" in audit.events()


@pytest.mark.asyncio
async def test_controlled_agent_whitelist_audit_and_takeover() -> None:
    audit = InMemoryAuditLog()
    takeovers: list[tuple[str, str, str]] = []

    async def _kb(args: Mapping[str, Any], _umo: str, _buyer: str) -> ToolResult:
        return ToolResult(ok=True, output=f"item={args.get('item_id')} 实价 99", summary="查知识库")

    async def _note(args: Mapping[str, Any], _umo: str, _buyer: str) -> ToolResult:
        return ToolResult(ok=True, output="已保存备注", summary=f"备注:{args.get('text')}")

    async def _on_takeover(umo: str, buyer: str, reason: str) -> None:
        takeovers.append((umo, buyer, reason))

    read_tool = FunctionTool(
        ToolSpec(name="get_item_knowledge", description="查商品", access=ToolAccess.READ),
        _kb,
    )
    write_tool = FunctionTool(
        ToolSpec(name="save_customer_note", description="记备注", access=ToolAccess.WRITE),
        _note,
    )
    takeover_tool = make_takeover_tool(_on_takeover)

    model = FakeToolModel(
        [
            ModelStepDecision(
                tool_call=ToolCall(name="unknown_tool"),
                matched_rules=("rule-1",),
            ),
            ModelStepDecision(
                tool_call=ToolCall(name="get_item_knowledge", arguments={"item_id": "1"})
            ),
            ModelStepDecision(
                tool_call=ToolCall(name="save_customer_note", arguments={"text": "意向强"})
            ),
            ModelStepDecision(reply="价格已经是实价了，不接受议价哦。"),
        ]
    )
    agent = ControlledToolAgent(
        model=model,
        base_system_prompt="[客服规则] 实价不议价",
        tools=(read_tool, write_tool, takeover_tool),
        audit=audit,
        max_steps=4,
    )
    res = await agent.run(
        umo="xianyu_shop1:buyer:b-1",
        event_id="evt-1",
        buyer_id="b-1",
        user_text="能便宜吗",
    )
    assert res.escalated is False
    assert res.reply == "价格已经是实价了，不接受议价哦。"
    assert res.trace.matched_rules == ["rule-1"]
    assert [s.kind for s in res.trace.steps] == [
        "tool_rejected",
        "tool_call",
        "tool_call",
        "final_reply",
    ]
    assert "agent.tool.rejected" in audit.events()
    assert "agent.tool.write" in audit.events()

    # 测试超步数强制转人工
    loop_model = FakeToolModel(
        [
            ModelStepDecision(
                tool_call=ToolCall(name="get_item_knowledge", arguments={"item_id": "1"})
            )
        ]
    )
    loop_agent = ControlledToolAgent(
        model=loop_model,
        base_system_prompt="[客服规则]",
        tools=(read_tool,),
        audit=audit,
        max_steps=2,
    )
    loop_res = await loop_agent.run(
        umo="xianyu_shop1:buyer:b-2",
        event_id="evt-2",
        buyer_id="b-2",
        user_text="循环测试",
    )
    assert loop_res.escalated is True
    assert loop_res.escalation_reason == "max_steps_exceeded"

    # 测试主动转人工工具
    esc_model = FakeToolModel(
        [
            ModelStepDecision(
                tool_call=ToolCall(
                    name="request_human_takeover",
                    arguments={"reason": "大额议价"},
                )
            )
        ]
    )
    esc_agent = ControlledToolAgent(
        model=esc_model,
        base_system_prompt="[客服规则]",
        tools=(takeover_tool,),
        audit=audit,
        max_steps=2,
    )
    esc_res = await esc_agent.run(
        umo="xianyu_shop1:buyer:b-3",
        event_id="evt-3",
        buyer_id="b-3",
        user_text="100件怎么算",
    )
    assert esc_res.escalated is True
    assert takeovers == [("xianyu_shop1:buyer:b-3", "b-3", "大额议价")]


@pytest.mark.asyncio
async def test_unified_pipeline_enforces_order_and_guard() -> None:
    audit = InMemoryAuditLog()
    traces = InMemoryTraceStore()
    mgr = AdapterManager(audit=audit)
    adapter = MockAdapter("xianyu_shop1", "xianyu")
    mgr.register(adapter)
    await mgr.start_adapter("xianyu_shop1")

    state_map: dict[str, str] = {"xianyu_shop1:buyer:paused-b": "paused"}
    escalations: list[str] = []

    async def _cmd(_ev: ChannelEvent, cmd: Command) -> str | None:
        return f"cmd={cmd.kind.value}"

    async def _esc(ev: ChannelEvent, reason: str) -> None:
        escalations.append(f"{ev.umo}:{reason}")

    # 护栏应拦截“最低价包邮”
    model = FakeToolModel([ModelStepDecision(reply="给您最低价包邮，今天保证发货！")])
    agent = ControlledToolAgent(
        model=model,
        base_system_prompt="[客服规则]",
        audit=audit,
    )
    pipeline = UnifiedPipeline(
        adapters=mgr,
        agent=agent,
        guard_check=check_reply,
        audit=audit,
        traces=traces,
        get_session_state=lambda umo: state_map.get(umo, "auto"),
        command_handler=_cmd,
        on_escalate=_esc,
    )

    # 1. paused 绝不自动回复
    paused_ev = ChannelEvent(
        channel="xianyu",
        event_id="e-paused",
        conversation_id="paused-b",
        sender_id="paused-b",
        text="还在吗",
        is_group=False,
        instance_id="xianyu_shop1",
    )
    out_paused = await pipeline.handle(paused_ev)
    assert out_paused.status is UnifiedStatus.PAUSED_SKIPPED
    assert model.calls == 0

    # 2. 指令优先（即使 paused 也可由运营指令处理）
    cmd_ev = ChannelEvent(
        channel="xianyu",
        event_id="e-cmd",
        conversation_id="paused-b",
        sender_id="admin",
        text="/status paused-b",
        is_group=False,
        instance_id="xianyu_shop1",
    )
    out_cmd = await pipeline.handle(cmd_ev)
    assert out_cmd.status is UnifiedStatus.COMMAND_HANDLED
    assert out_cmd.reply == "cmd=status"
    assert model.calls == 0

    # 3. 正常入站 -> Agent -> 护栏拦截 -> 兜底话术 + 捞人 + 轨迹
    buyer_ev = ChannelEvent(
        channel="xianyu",
        event_id="e-buy-1",
        conversation_id="b-1",
        sender_id="b-1",
        text="最低多少钱",
        is_group=False,
        instance_id="xianyu_shop1",
    )
    out_guard = await pipeline.handle(buyer_ev)
    assert out_guard.status is UnifiedStatus.GUARD_BLOCKED
    assert out_guard.reply == "稍等，我帮您确认一下"
    assert len(escalations) == 1
    assert len(traces.list_by_umo("xianyu_shop1:buyer:b-1")) == 1
    assert traces.list_by_umo("xianyu_shop1:buyer:b-1")[0].guard_blocked is True

    # 4. 重复 event_id 幂等丢弃
    out_dup = await pipeline.handle(buyer_ev)
    assert out_dup.status is UnifiedStatus.DUPLICATE


@pytest.mark.asyncio
async def test_tool_summary_redacts_phone_and_escalate_error_is_isolated() -> None:
    audit = InMemoryAuditLog()
    traces = InMemoryTraceStore()
    mgr = AdapterManager(audit=audit)
    adapter = MockAdapter("xianyu_shop1", "xianyu")
    mgr.register(adapter)
    await mgr.start_adapter("xianyu_shop1")

    async def _note(_args: Mapping[str, Any], _umo: str, _buyer: str) -> ToolResult:
        return ToolResult(ok=True, output="买家电话 13812345678\n要求加急")

    write_tool = FunctionTool(
        ToolSpec(name="save_customer_note", description="记备注", access=ToolAccess.WRITE),
        _note,
    )
    model = FakeToolModel(
        [
            ModelStepDecision(tool_call=ToolCall(name="save_customer_note", arguments={})),
            ModelStepDecision(reply="给您最低价包邮！"),
        ]
    )
    agent = ControlledToolAgent(
        model=model,
        base_system_prompt="[客服规则]",
        tools=(write_tool,),
        audit=audit,
    )

    async def _broken_escalate(_ev: ChannelEvent, _reason: str) -> None:
        raise RuntimeError("notify down")

    pipeline = UnifiedPipeline(
        adapters=mgr,
        agent=agent,
        guard_check=check_reply,
        audit=audit,
        traces=traces,
        on_escalate=_broken_escalate,
    )
    ev = ChannelEvent(
        channel="xianyu",
        event_id="e-redact-1",
        conversation_id="b-redact",
        sender_id="b-redact",
        text="联系我",
        is_group=False,
        instance_id="xianyu_shop1",
    )
    out = await pipeline.handle(ev)
    # 即使捞人通知异常，兜底话术仍必须成功发回并落轨迹 + 写错误审计
    assert out.status is UnifiedStatus.GUARD_BLOCKED
    assert adapter.sent == [("buyer", "b-redact", "稍等，我帮您确认一下")]
    assert "pipeline.escalate_error" in audit.events()

    recorded = traces.list_by_umo("xianyu_shop1:buyer:b-redact")
    assert len(recorded) == 1
    tool_step = recorded[0].steps[0]
    assert "13812345678" not in tool_step.summary
    assert "138****78" in tool_step.summary
    for entry in audit.read_all():
        assert "13812345678" not in entry.summary
