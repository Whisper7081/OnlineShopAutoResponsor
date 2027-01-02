"""统一消息管线（UnifiedPipeline，阶段 1 最小闭环）。

所有渠道入站 `ChannelEvent` 共用同一条 5 步流水线（顺序即硬性约束）：
1. 前置硬规则：幂等去重 → 白名单 → 限流 → 会话状态（closed 丢弃 / paused 绝不自动回复）；
2. 指令优先：命中 `core.commands.parse_command` 直接交给指令处理器，不进 Agent；
3. Agent 运行器：未被拦截的非指令消息交给 `AgentRunner`；
4. 后置硬护栏：强制过 `guard_check`（`agent.guard.check_reply`），不通过则转人工兜底；
5. 发送 + 审计 + 轨迹记录：通过 `AdapterManager.send_by_umo()` 发回原 `umo`。

本模块仅依赖 `core/` 协议，严禁直接 import `agent/`。
"""

from __future__ import annotations

import inspect
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

from core.adapters import AdapterManager
from core.agent import AgentRunner, AgentTrace, TraceStore
from core.audit import AuditEntry, AuditSink
from core.channel import ChannelEvent, parse_umo
from core.commands import Command, CommandKind, parse_command
from core.outbound import OutboundGate, OutboundRequest, OutboundStatus
from core.plugins import PluginRegistry

__all__ = [
    "ChannelDispatchResult",
    "ChannelHandler",
    "GuardCheckResult",
    "UnifiedOutcome",
    "UnifiedPipeline",
    "UnifiedStatus",
]

DEFAULT_FALLBACK_REPLY = "稍等，我帮您确认一下"
_DEDUPE_WINDOW = 512


class UnifiedStatus(StrEnum):
    REPLIED = "replied"
    COMMAND_HANDLED = "command_handled"
    IGNORED = "ignored"
    ADAPTER_STOPPED = "adapter_stopped"
    PLUGIN_BLOCKED = "plugin_blocked"
    ESCALATED = "escalated"
    GUARD_BLOCKED = "guard_blocked"
    DUPLICATE = "duplicate"
    NOT_ALLOWED = "not_allowed"
    RATE_LIMITED = "rate_limited"
    PAUSED_SKIPPED = "paused_skipped"
    CLOSED_SKIPPED = "closed_skipped"


@dataclass(frozen=True, slots=True)
class ChannelDispatchResult:
    handled: bool
    reply: str | None = None
    reason: str = ""


ChannelHandler = Callable[[ChannelEvent], Awaitable[ChannelDispatchResult]]


class GuardCheckResult(Protocol):
    @property
    def ok(self) -> bool: ...

    @property
    def reasons(self) -> tuple[str, ...]: ...


@dataclass(frozen=True, slots=True)
class UnifiedOutcome:
    status: UnifiedStatus
    umo: str
    reply: str | None = None
    reason: str = ""
    trace: AgentTrace | None = None


CommandHandler = Callable[[ChannelEvent, Command], Awaitable[str | None]]
GuardChecker = Callable[[str], GuardCheckResult]
StateGetter = Callable[[str], "str | Awaitable[str]"]  # 返回 "auto" / "paused" / "closed"
AllowChecker = Callable[[ChannelEvent], bool]
RateLimiter = Callable[[ChannelEvent], bool]  # True=放行，False=限流
EscalationHook = Callable[[ChannelEvent, str], Awaitable[None]]


class UnifiedPipeline:
    """AstrBot 风格的跨渠道统一消息流水线。"""

    def __init__(
        self,
        *,
        adapters: AdapterManager,
        agent: AgentRunner,
        guard_check: GuardChecker,
        audit: AuditSink | None = None,
        traces: TraceStore | None = None,
        get_session_state: StateGetter | None = None,
        is_allowed: AllowChecker | None = None,
        allow_rate: RateLimiter | None = None,
        command_handler: CommandHandler | None = None,
        on_escalate: EscalationHook | None = None,
        plugins: PluginRegistry | None = None,
        fallback_reply: str = DEFAULT_FALLBACK_REPLY,
        dedupe_window: int = _DEDUPE_WINDOW,
        outbound_gate: OutboundGate | None = None,
    ) -> None:
        self._adapters = adapters
        self._agent = agent
        self._guard_check = guard_check
        self._audit = audit
        self._traces = traces
        self._get_session_state = get_session_state or (lambda _umo: "auto")
        self._is_allowed = is_allowed or (lambda _event: True)
        self._allow_rate = allow_rate or (lambda _event: True)
        self._command_handler = command_handler
        self._on_escalate = on_escalate
        self._plugins = plugins
        self._fallback_reply = fallback_reply
        self._seen: deque[str] = deque(maxlen=max(1, dedupe_window))
        self._seen_set: set[str] = set()
        self._outbound = outbound_gate or OutboundGate(
            adapters=adapters,
            guard_check=guard_check,
            audit=audit,
            get_session_state=get_session_state,
        )

    @property
    def outbound_gate(self) -> OutboundGate:
        """所有出口共用的统一出站网关。"""
        return self._outbound

    async def _state(self, umo: str) -> str:
        state = self._get_session_state(umo)
        if inspect.isawaitable(state):
            state = await state
        return str(state)

    async def dispatch_channel(
        self,
        event: ChannelEvent,
        *,
        handler: ChannelHandler,
    ) -> UnifiedOutcome:
        """跨渠道统一分发入口（含适配器停止门禁）。

        所有渠道适配层都经此进入：适配器停止门禁 → 幂等 → 白名单 → 限流
        → 会话状态（非指令消息）→ 渠道 handler → 后置护栏。
        指令消息（pause/resume/reply/...）跳过会话状态门禁，确保运营在
        paused 会话上仍可恢复；但非指令消息在 paused/closed 时绝不会进入 handler。
        """
        stopped = self._check_adapter_running(event)
        if stopped is not None:
            return stopped
        if self._is_duplicate(event.event_id):
            return UnifiedOutcome(
                status=UnifiedStatus.DUPLICATE, umo=event.umo, reason="duplicate_event"
            )
        if not self._is_allowed(event):
            self._write_audit(
                event="pipeline.denied",
                umo=event.umo,
                event_id=event.event_id,
                summary="未通过白名单校验",
                result="blocked",
            )
            return UnifiedOutcome(
                status=UnifiedStatus.NOT_ALLOWED, umo=event.umo, reason="not_allowed"
            )
        if not self._allow_rate(event):
            self._write_audit(
                event="pipeline.rate_limited",
                umo=event.umo,
                event_id=event.event_id,
                summary="触发限流，跳过自动处理",
                result="blocked",
            )
            return UnifiedOutcome(
                status=UnifiedStatus.RATE_LIMITED, umo=event.umo, reason="rate_limited"
            )
        is_command = parse_command(event.text).kind is not CommandKind.NOT_COMMAND
        # 非指令消息：paused/closed 只记录入站，不调用 LLM、不自动回复。
        # 这里先放行到渠道 handler 做“记录入站”，再对它的回复执行 paused 二次门禁。
        # 这样既不会自动回复，也不会丢失人工接管期间的买家上下文。
        state = await self._state(event.umo)
        if state == "closed" and not is_command:
            return UnifiedOutcome(
                status=UnifiedStatus.CLOSED_SKIPPED,
                umo=event.umo,
                reason="session_closed",
            )
        if state == "paused" and not is_command:
            self._write_audit(
                event="pipeline.paused_skip",
                umo=event.umo,
                event_id=event.event_id,
                summary="会话已暂停，绝不自动回复",
            )
        # 渠道 handler 负责该渠道的指令业务；统一管线已先行完成幂等/白名单/
        # 限流/状态门禁，并对 handler 返回的非指令文本回复再做一次护栏。
        res = await handler(event)
        status = UnifiedStatus.COMMAND_HANDLED if res.handled else UnifiedStatus.IGNORED
        reply = res.reply
        if state in {"paused", "closed"} and not is_command:
            # 渠道 handler 可能在上面记录了入站消息，但其任何自动回复都不得外发。
            reply = None
            status = (
                UnifiedStatus.PAUSED_SKIPPED
                if state == "paused"
                else UnifiedStatus.CLOSED_SKIPPED
            )
        if reply and not is_command:
            guard_res = self._guard_check(reply)
            if not guard_res.ok:
                self._write_audit(
                    event="pipeline.guard_blocked",
                    umo=event.umo,
                    event_id=event.event_id,
                    summary="候选回复未通过护栏: " + "; ".join(guard_res.reasons),
                    result="blocked",
                )
                return UnifiedOutcome(
                    status=UnifiedStatus.GUARD_BLOCKED,
                    umo=event.umo,
                    reply=self._fallback_reply,
                    reason="; ".join(guard_res.reasons) or "guard_blocked",
                )
        return UnifiedOutcome(
            status=status,
            umo=event.umo,
            reply=reply,
            reason=res.reason,
        )

    def _check_adapter_running(self, event: ChannelEvent) -> UnifiedOutcome | None:
        instance_id, _target_type, _target_id = parse_umo(event.umo)
        if self._adapters.get(instance_id) is not None and not self._adapters.is_running(
            instance_id
        ):
            self._write_audit(
                event="pipeline.adapter_stopped",
                umo=event.umo,
                event_id=event.event_id,
                summary=f"适配器 {instance_id} 已停止，忽略入站事件",
                result="skipped",
            )
            return UnifiedOutcome(
                status=UnifiedStatus.ADAPTER_STOPPED,
                umo=event.umo,
                reason="adapter_stopped",
            )
        return None

    async def handle(
        self,
        event: ChannelEvent,
        *,
        history: tuple[tuple[str, str], ...] = (),
        item_context: str = "",
    ) -> UnifiedOutcome:
        stopped = self._check_adapter_running(event)
        if stopped is not None:
            return stopped

        umo = event.umo

        # 1a. 幂等去重
        if self._is_duplicate(event.event_id):
            return UnifiedOutcome(status=UnifiedStatus.DUPLICATE, umo=umo, reason="duplicate_event")

        # 1b. 白名单 / 管理员校验
        if not self._is_allowed(event):
            self._write_audit(
                event="pipeline.denied",
                umo=umo,
                event_id=event.event_id,
                summary="未通过白名单校验",
                result="blocked",
            )
            return UnifiedOutcome(status=UnifiedStatus.NOT_ALLOWED, umo=umo, reason="not_allowed")

        # 1c. 频率限制
        if not self._allow_rate(event):
            self._write_audit(
                event="pipeline.rate_limited",
                umo=umo,
                event_id=event.event_id,
                summary="触发限流，跳过自动处理",
                result="blocked",
            )
            return UnifiedOutcome(
                status=UnifiedStatus.RATE_LIMITED, umo=umo, reason="rate_limited"
            )

        # 2. 指令优先（即使会话处于 paused，运营仍可用 resume/status 等指令控制）
        cmd = parse_command(event.text)
        if cmd.kind is not CommandKind.NOT_COMMAND:
            if self._command_handler is not None:
                reply_text = await self._command_handler(event, cmd)
                # 指令回复由渠道层使用自己的被动回复通道（如 QQ reply_to_msg_id），
                # 这里只把 reply_text 回传给渠道，避免统一管线重复主动发送。
                self._write_audit(
                    event="pipeline.command",
                    umo=umo,
                    event_id=event.event_id,
                    summary=f"指令优先执行: {cmd.kind.value}",
                )
                return UnifiedOutcome(
                    status=UnifiedStatus.COMMAND_HANDLED,
                    umo=umo,
                    reply=reply_text,
                    reason=cmd.kind.value,
                )
            # 没有注入指令处理器时，不能让“看起来像指令”的文本落入 Agent 自动回复。
            return UnifiedOutcome(
                status=UnifiedStatus.IGNORED,
                umo=umo,
                reason="command_handler_not_configured",
            )

        # 1d. 会话状态硬门禁：closed 丢弃 / paused 绝不自动回复
        state = await self._state(umo)
        if state == "closed":
            return UnifiedOutcome(
                status=UnifiedStatus.CLOSED_SKIPPED, umo=umo, reason="session_closed"
            )
        if state == "paused":
            self._write_audit(
                event="pipeline.paused_skip",
                umo=umo,
                event_id=event.event_id,
                summary="会话已暂停，绝不自动回复",
            )
            return UnifiedOutcome(
                status=UnifiedStatus.PAUSED_SKIPPED, umo=umo, reason="session_paused"
            )

        # 2b. 轻量插件 before_event（严格位于 paused/closed/限流门禁之后）
        if self._plugins is not None:
            hooked_event, blocked_by = await self._plugins.run_before_event(event)
            if hooked_event is None:
                self._write_audit(
                    event="pipeline.plugin_blocked",
                    umo=umo,
                    event_id=event.event_id,
                    summary=f"被插件 {blocked_by} 拦截",
                    result="blocked",
                )
                return UnifiedOutcome(
                    status=UnifiedStatus.PLUGIN_BLOCKED,
                    umo=umo,
                    reason=f"plugin_blocked:{blocked_by}",
                )
            event = hooked_event

        # 3. 未被拦截 → 交给受控 Agent 运行器
        result = await self._agent.run(
            umo=umo,
            event_id=event.event_id,
            buyer_id=event.sender_id,
            user_text=event.text,
            history=history,
            item_context=item_context,
        )
        trace = result.trace

        # 3a. 生成期间会话可能被人工暂停/关闭：发送前强制重新读取状态，
        # 绝不把旧快照下的回复发给已 paused 的会话。
        latest_state = await self._state(umo)
        if latest_state in {"paused", "closed"}:
            self._write_audit(
                event="pipeline.state_changed",
                umo=umo,
                event_id=event.event_id,
                summary=f"生成期间会话状态变为 {latest_state}，丢弃候选回复",
                result="skipped",
            )
            return UnifiedOutcome(
                status=UnifiedStatus.PAUSED_SKIPPED
                if latest_state == "paused"
                else UnifiedStatus.CLOSED_SKIPPED,
                umo=umo,
                reason=f"session_{latest_state}",
                trace=trace,
            )

        # 3b. 轻量插件 after_reply 装饰（装饰结果仍必过下方 guard_check 后置护栏）
        outbound = result.reply
        if self._plugins is not None and not result.escalated:
            outbound = await self._plugins.run_after_reply(event, outbound)

        # 4. 后置硬护栏：所有对外输出必过 guard_check
        status = UnifiedStatus.ESCALATED if result.escalated else UnifiedStatus.REPLIED
        reason = result.escalation_reason

        guard_res = self._guard_check(outbound)
        if not guard_res.ok:
            trace.guard_blocked = True
            trace.guard_reasons.extend(guard_res.reasons)
            trace.escalated = True
            trace.escalation_reason = "guard_blocked"
            outbound = self._fallback_reply
            status = UnifiedStatus.GUARD_BLOCKED
            reason = "; ".join(guard_res.reasons) or "guard_blocked"

        if status in (UnifiedStatus.ESCALATED, UnifiedStatus.GUARD_BLOCKED):
            if self._on_escalate is not None:
                try:
                    await self._on_escalate(event, reason or "escalated")
                except Exception as exc:
                    self._write_audit(
                        event="pipeline.escalate_error",
                        umo=umo,
                        event_id=event.event_id,
                        summary=f"捞人通知异常（不阻断兜底回复）: {exc.__class__.__name__}",
                        result="error",
                    )

        # 5. 统一出站门禁（授权/状态/护栏/幂等/审计）后发送 + 轨迹落盘
        try:
            result_out = await self._outbound.send(
                OutboundRequest(
                    umo=umo,
                    text=outbound,
                    actor="unified_pipeline",
                    event_id=event.event_id,
                    audience="buyer",
                    require_guard=True,
                    require_auto_state=True,
                )
            )
            if result_out.status is OutboundStatus.BLOCKED:
                if self._traces is not None:
                    self._traces.record(trace)
                blocked_status = (
                    UnifiedStatus.PAUSED_SKIPPED
                    if result_out.reason == "session_paused"
                    else UnifiedStatus.CLOSED_SKIPPED
                    if result_out.reason == "session_closed"
                    else UnifiedStatus.GUARD_BLOCKED
                )
                return UnifiedOutcome(
                    status=blocked_status, umo=umo, reason=result_out.reason, trace=trace
                )
            if result_out.status is OutboundStatus.UNKNOWN:
                if self._traces is not None:
                    self._traces.record(trace)
                raise RuntimeError("outbound_unconfirmed")
        except Exception:
            if self._traces is not None:
                self._traces.record(trace)
            raise
        if self._traces is not None:
            self._traces.record(trace)
        self._write_audit(
            event="pipeline.reply",
            umo=umo,
            event_id=event.event_id,
            summary=f"status={status.value} ({len(outbound)} 字)",
            result="ok" if status is UnifiedStatus.REPLIED else "escalated",
            extra={"escalated": status is not UnifiedStatus.REPLIED, "reason": reason},
        )
        return UnifiedOutcome(
            status=status,
            umo=umo,
            reply=outbound,
            reason=reason,
            trace=trace,
        )

    def _is_duplicate(self, event_id: str) -> bool:
        key = event_id.strip()
        if not key:
            return False
        if key in self._seen_set:
            return True
        if len(self._seen) == self._seen.maxlen:
            oldest = self._seen.popleft()
            self._seen_set.discard(oldest)
        self._seen.append(key)
        self._seen_set.add(key)
        return False

    def _write_audit(
        self,
        *,
        event: str,
        umo: str,
        event_id: str,
        summary: str,
        result: str = "ok",
        extra: dict[str, object] | None = None,
    ) -> None:
        if self._audit is None:
            return
        self._audit.write(
            AuditEntry(
                event=event,
                actor="unified_pipeline",
                target=umo,
                msg_id=event_id or None,
                summary=summary,
                result=result,
                extra=extra or {},
            )
        )
