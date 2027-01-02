"""消息处理管线。

一次入站消息的完整链路（顺序即硬性约束）：
1. 幂等：同一 msg_id 重复到达直接丢弃，不回复、不重复通知；
2. 会话状态：closed 不处理；paused 只记录不回复；
3. 定制意图：发固定话术（QQ 群转发在 P1 接 notify）；
4. 生成：只依据商品详情 + 回复规则，不编造；
5. 护栏：LLM 输出必须过 check_reply，不通过则不发，降级人工接管；
6. 发送 + 审计。

LLM 异常同样降级为人工接管，绝不对外发送半成品。
"""

from __future__ import annotations

import asyncio
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import Any
from weakref import WeakValueDictionary

from agent.context import ItemTracker, profile_memory
from agent.guard import check_reply
from agent.llm import ChatTurn, LLMClient, LLMError
from agent.persona import PersonaRegistry
from agent.ratelimit import SlidingWindowLimiter
from agent.rules import ReplyRules, build_system_prompt, extract_section
from config import Settings
from core.agent import AgentRunner, AgentTrace, TraceStep, TraceStore
from core.audit import AuditEntry, AuditSink
from core.channel import MessageChain, MessageSegment, format_umo
from core.learning import JournalSink
from core.notify import (
    CustomizationNotice,
    EscalationNotice,
    Notifier,
    ReplyReporter,
    ReplyReportNotice,
)
from core.recovery import RecoveryStore
from core.turn import AutomaticTurn, current_turn
from items_kb import ItemKnowledgeRecord, ItemKnowledgeStore
from learning.playbook import Playbook
from learning.store import LearningStore
from monitor.service import MonitorService
from session.machine import SessionMachine
from session.models import (
    BuyerSession,
    ChatMessage,
    ChatRole,
    SessionState,
    compress_messages_to_summary,
)
from session.store import SessionStore
from xianyu.protocol import InboundMessage, ItemInfo, XianyuChannel

_SEND_IMAGE_RE = re.compile(r"\[SEND_IMAGE:([A-Za-z0-9_.-]{1,64})\]")
MAX_IMAGES_PER_REPLY = 3

ESCALATION_REPLY = "稍等，我帮您确认一下"
#: 兜底定制话术；`reply-rules.md` 的 `## 定制订单话术` 存在时优先用文件里的版本。
CUSTOMIZATION_REPLY = "图片已收到，我们会尽快确认并联系您。"
#: 规则文件里承载定制固定话术的二级标题。
CUSTOMIZATION_SECTION = "定制订单话术"
SUMMARY_LIMIT = 40


class OutcomeStatus(StrEnum):
    REPLIED = "replied"
    CUSTOMIZATION_FORWARDED = "customization_forwarded"
    ESCALATED = "escalated"
    PAUSED_SKIPPED = "paused_skipped"
    CLOSED_SKIPPED = "closed_skipped"
    DUPLICATE = "duplicate"
    RATE_LIMITED = "rate_limited"
    DELIVERY_PENDING = "delivery_pending"


@dataclass(frozen=True, slots=True)
class PipelineOutcome:
    status: OutcomeStatus
    reply: str | None = None
    reason: str | None = None


def _summarize(text: str) -> str:
    flat = " ".join(text.split())
    return flat if len(flat) <= SUMMARY_LIMIT else flat[:SUMMARY_LIMIT] + "…"


def _format_item(item: ItemInfo) -> str:
    """把商品详情转成提示词片段；缺失字段写明“未提供”，禁止猜测。"""
    parts = [f"商品ID：{item.item_id}"]
    parts.append(f"标题：{item.title or '未提供'}")
    parts.append(f"描述：{item.description or '未提供'}")
    parts.append(f"价格：{item.price or '未提供'}")
    parts.append(f"成色：{item.condition or '未提供'}")
    if item.attributes:
        attrs = "；".join(f"{key}={value}" for key, value in item.attributes.items())
        parts.append(f"属性：{attrs}")
    else:
        parts.append("属性：未提供")
    return "[商品详情]\n" + "\n".join(parts)


def _format_message(message: ChatMessage) -> str:
    who = {
        ChatRole.BUYER: "买家",
        ChatRole.AGENT: "客服(自动)",
        ChatRole.HUMAN: "客服(真人)",
    }[message.role]
    return f"{who}：{message.text}"


def _format_human_baseline(message: ChatMessage) -> str:
    """人工接管后的口径基准：resume 后自动回复必须与之保持一致（AGENTS.md §5.7）。"""
    return (
        "[口径基准] 最近一条真人客服回复（人工接管期间发出）：\n"
        f"{message.text}\n"
        "要求：与上述口径保持一致，不得矛盾、不得重复承诺，也不得推翻真人已给出的答复。"
    )


def _format_item_knowledge(record: ItemKnowledgeRecord) -> str:
    """把运营录入的本地商品补充资料与可发送图片说明格式化为上下文。"""
    parts: list[str] = []
    if record.notes:
        parts.append(f"[商品补充资料（{record.item_id}）]\n{record.notes}")
    if record.images:
        img_lines = [
            f"[可发送商品图片清单（{record.item_id}）]"
            "（如果买家问题符合以下某张图的发送说明，请在回复末尾附带标记 [SEND_IMAGE:图片ID]，"
            f"最多 {MAX_IMAGES_PER_REPLY} 张；不需要发图则不要输出标记）："
        ]
        for img in record.images:
            img_lines.append(f"- {img.image_id}：{img.send_note}")
        parts.append("\n".join(img_lines))
    return "\n\n".join(parts)


def extract_image_directives(reply: str) -> tuple[str, list[str]]:
    """提取并剥离 LLM 回复中的 `[SEND_IMAGE:<image_id>]` 标记（去重，上限 3 张）。"""
    found = _SEND_IMAGE_RE.findall(reply)
    unique_ids: list[str] = []
    for image_id in found:
        if image_id not in unique_ids:
            unique_ids.append(image_id)
        if len(unique_ids) >= MAX_IMAGES_PER_REPLY:
            break
    cleaned = _SEND_IMAGE_RE.sub("", reply).strip()
    return cleaned, unique_ids


def parse_reply_chain(raw_reply: str) -> MessageChain:
    """将 LLM 原始回复解析为跨渠道 `MessageChain`（文本段 + 图片 ID 段）。"""
    cleaned, image_ids = extract_image_directives(raw_reply)
    segments: list[MessageSegment] = []
    if cleaned:
        segments.append(MessageSegment(kind="text", text=cleaned))
    for image_id in image_ids:
        segments.append(MessageSegment(kind="image", image_id=image_id))
    return MessageChain(segments=tuple(segments))


class SupportAgent:
    def __init__(
        self,
        *,
        settings: Settings,
        channel: XianyuChannel,
        store: SessionStore,
        machine: SessionMachine,
        rules: ReplyRules,
        llm: LLMClient,
        audit: AuditSink,
        notifier: Notifier | None = None,
        reporter: ReplyReporter | None = None,
        item_tracker: ItemTracker | None = None,
        items_kb: ItemKnowledgeStore | None = None,
        playbook: Playbook | None = None,
        journal: JournalSink | None = None,
        learning_store: LearningStore | None = None,
        monitor: MonitorService | None = None,
        rate_limiter: SlidingWindowLimiter | None = None,
        trace_store: TraceStore | None = None,
        tool_agent: AgentRunner | None = None,
        persona_registry: PersonaRegistry | None = None,
        vision_llm: LLMClient | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        recovery: RecoveryStore | None = None,
    ) -> None:
        self._settings = settings
        self._channel = channel
        self._store = store
        self._machine = machine
        self._rules = rules
        self._llm = llm
        self._vision_llm = vision_llm
        self._audit = audit
        self._notifier = notifier
        self._reporter = reporter
        self._item_tracker = item_tracker
        self._items_kb = items_kb
        self._playbook = playbook
        self._journal = journal
        self._learning_store = learning_store
        self._monitor = monitor
        self._rate_limiter = rate_limiter or SlidingWindowLimiter(
            settings.auto_reply_rate_limit_per_minute, window_seconds=60.0
        )
        self._trace_store = trace_store
        self._tool_agent = tool_agent
        self._persona_registry = persona_registry
        self._sleep = sleep
        self._recovery = recovery or RecoveryStore()
        self._turn_locks: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()
        self._notice_lock = asyncio.Lock()
        # 定制固定话术优先取规则文件里的版本（§5.5：话术以 reply-rules.md 为准）
        self._customization_reply = (
            extract_section(rules, CUSTOMIZATION_SECTION) or CUSTOMIZATION_REPLY
        )

    def replace_rules(self, rules: ReplyRules) -> None:
        """热重载回复规则（`POST /api/rules/reload`）：下一次生成即生效。

        同时刷新从规则文件里提取的定制固定话术，保持与 system prompt 同源。
        """
        self._rules = rules
        self._customization_reply = (
            extract_section(rules, CUSTOMIZATION_SECTION) or CUSTOMIZATION_REPLY
        )

    # ------------------------------------------------------------------ 入口
    async def handle(self, inbound: InboundMessage) -> PipelineOutcome:
        lock = self._turn_locks.setdefault(inbound.buyer_id, asyncio.Lock())
        async with lock:
            token = current_turn.set(None)
            job = await self._recovery.prepare(
                inbound.buyer_id, inbound.msg_id, "turn", self._inbound_payload(inbound)
            )
            try:
                if job["state"] in {"unknown", "sending", "processing"}:
                    return PipelineOutcome(OutcomeStatus.DELIVERY_PENDING, reason="needs_review")
                if job["state"] in {"confirmed", "resolved"}:
                    return PipelineOutcome(OutcomeStatus.DUPLICATE)
                await self._recovery.update(job["id"], "processing")
                try:
                    async with asyncio.timeout(self._settings.agent_turn_timeout_seconds):
                        outcome = await self._handle(inbound)
                except TimeoutError:
                    outcome = await self._escalate(inbound, reason="turn_timeout")
                except Exception:
                    await self._hold_delivery(inbound, reason="processing_failed")
                    outcome = PipelineOutcome(OutcomeStatus.DELIVERY_PENDING, reason="needs_review")
                await self._recovery.update(
                    job["id"],
                    "unknown" if outcome.status is OutcomeStatus.DELIVERY_PENDING else "confirmed",
                    reason=outcome.reason or "",
                )
                return outcome
            except asyncio.CancelledError:
                # processing/sending 状态持久化，重启后转为 unknown，由人工核对。
                raise
            finally:
                current_turn.reset(token)

    async def _handle(self, inbound: InboundMessage) -> PipelineOutcome:
        started = time.perf_counter()
        # 和历史回填共享同一把锁。判重与落库之间不调用监控、LLM 或外部平台。
        async with self._machine.buyer_lock(inbound.buyer_id):
            session = await self._machine.get(inbound.buyer_id)
            current_turn.set(
                AutomaticTurn(inbound.buyer_id, inbound.msg_id, session.control_version)
            )
            if session.state is SessionState.CLOSED:
                self._log("message.skipped", inbound, result="closed", summary="会话已关闭")
                return PipelineOutcome(OutcomeStatus.CLOSED_SKIPPED)
            if session.has_inbound_id(inbound.msg_id) or any(
                message.msg_id == inbound.msg_id for message in session.messages
            ):
                self._log(
                    "message.duplicate", inbound, result="duplicate", summary="重复消息已忽略"
                )
                return PipelineOutcome(OutcomeStatus.DUPLICATE)

            resolved_item_id = self._resolve_item_id(inbound)
            if not resolved_item_id and len(session.item_ids) == 1:
                resolved_item_id = session.item_ids[0]
            if resolved_item_id:
                if self._item_tracker is not None:
                    self._item_tracker.remember(inbound.buyer_id, resolved_item_id)
                if not inbound.item_id:
                    inbound = replace(inbound, item_id=resolved_item_id)
            session = await self._machine.record_inbound(inbound)
            self._record_journal(
                inbound,
                role="buyer",
                text=inbound.text or ("[图片]" if inbound.image_urls else "") or "[附件]",
                kind="customization" if inbound.wants_customization else "message",
                item_id=resolved_item_id,
                image_urls=inbound.image_urls,
                msg_id=inbound.msg_id,
            )

        await self._observe_monitor(inbound)
        if session.state is SessionState.PAUSED:
            self._log("reply.skipped", inbound, result="paused", summary="真人接管中，只记录不回复")
            return PipelineOutcome(OutcomeStatus.PAUSED_SKIPPED)

        # 先只读判断是否已达上限：超限时不调用 LLM、不转发通知，避免浪费与副作用
        if self._rate_limiter.is_limited():
            return self._rate_limited(inbound)
        # 生成前最后一次状态确认：从入口到 record_inbound 之间可能已被暂停。
        latest = await self._machine.get(inbound.buyer_id)
        if latest.state is not SessionState.AUTO:
            self._log(
                "reply.skipped",
                inbound,
                result=latest.state.value,
                summary="生成前会话已暂停/关闭，跳过自动回复",
            )
            return PipelineOutcome(
                OutcomeStatus.PAUSED_SKIPPED
                if latest.state is SessionState.PAUSED
                else OutcomeStatus.CLOSED_SKIPPED
            )

        should_customize = (
            inbound.has_attachment or inbound.has_customization_keyword
            if self._settings.vision_understanding_enabled
            else inbound.wants_customization
        )
        if should_customize:
            # 定制订单：固定话术（不承诺价格/交期）+ 转发人工群；通知失败不影响对买家的回复
            if not self._allow_auto_reply():
                return self._rate_limited(inbound)
            outcome = await self._send(
                inbound,
                self._customization_reply,
                OutcomeStatus.CUSTOMIZATION_FORWARDED,
                item_id=resolved_item_id,
            )
            self._record_trace(
                inbound,
                started=started,
                matched_rules=[CUSTOMIZATION_SECTION],
                steps=[
                    TraceStep(
                        step=1,
                        kind="final_reply",
                        summary="命中定制固定话术并转发人工群",
                        ok=True,
                    )
                ],
            )
            await self._notify_customization(inbound)
            return outcome

        if self._tool_agent is not None:
            return await self._handle_with_tool_agent(
                inbound, session, resolved_item_id=resolved_item_id
            )

        try:
            raw_reply, gen_item_id = await self._generate(inbound, session)
        except LLMError as exc:
            reason = f"llm_error:{type(exc).__name__}"
            self._record_trace(
                inbound,
                started=started,
                steps=[
                    TraceStep(
                        step=1,
                        kind="error",
                        summary=f"LLM 生成失败: {type(exc).__name__}",
                        ok=False,
                    )
                ],
                escalated=True,
                escalation_reason=reason,
            )
            return await self._escalate(inbound, reason=reason)

        final_item_id = gen_item_id or resolved_item_id
        reply, requested_images = extract_image_directives(raw_reply)
        guard = check_reply(reply, max_chars=self._settings.max_reply_chars)
        if not guard.ok:
            reason = "guard:" + ",".join(violation.value for violation in guard.violations)
            self._record_trace(
                inbound,
                started=started,
                steps=[
                    TraceStep(
                        step=1,
                        kind="final_reply",
                        summary=f"候选回复未通过护栏 ({len(guard.violations)} 项违规)",
                        ok=False,
                    )
                ],
                guard_blocked=True,
                guard_reasons=list(guard.reasons),
                escalated=True,
                escalation_reason=reason,
            )
            return await self._escalate(inbound, reason=reason)

        # 自动回复频率上限：护栏降级话术不占额度；超限只记录消息并审计（窗口滚动后恢复）
        if not self._allow_auto_reply():
            return self._rate_limited(inbound)
        outcome = await self._send(inbound, reply, OutcomeStatus.REPLIED, item_id=final_item_id)
        self._record_trace(
            inbound,
            started=started,
            steps=[
                TraceStep(
                    step=1,
                    kind="final_reply",
                    summary=f"自动回复已发送 ({len(reply)} 字)",
                    ok=True,
                )
            ],
        )
        if requested_images and final_item_id:
            await self._send_item_images(inbound, final_item_id, requested_images)
        return outcome

    async def _handle_with_tool_agent(
        self,
        inbound: InboundMessage,
        session: BuyerSession,
        *,
        resolved_item_id: str | None,
    ) -> PipelineOutcome:
        """受控 Tool-Calling Agent 生成路径：仍强制经过 check_reply 后置护栏与限流。"""
        assert self._tool_agent is not None
        umo = format_umo("xianyu_default", "buyer", inbound.buyer_id)
        history = tuple(
            ("user" if msg.role is ChatRole.BUYER else "assistant", _format_message(msg))
            for msg in session.recent(self._settings.session_history_limit)
        )
        item_ctx = ""
        if resolved_item_id:
            item = await self._channel.get_item_info(resolved_item_id)
            if item is not None:
                if self._items_kb is not None:
                    self._items_kb.upsert_snapshot(item)
                item_ctx = _format_item(item)
        summary_text = self._build_session_summary(session)
        if summary_text:
            block = f"[历史对话摘要]\n{summary_text}"
            item_ctx = f"{item_ctx}\n\n{block}" if item_ctx else block
        try:
            result = await self._tool_agent.run(
                umo=umo,
                event_id=inbound.msg_id,
                buyer_id=inbound.buyer_id,
                user_text=inbound.text,
                history=history,
                item_context=item_ctx,
                image_urls=(
                    inbound.image_urls if self._settings.vision_understanding_enabled else ()
                ),
            )
        except Exception as exc:
            # 工具 Agent 内部异常（如审计落盘失败）不得让消息静默丢失：
            # 统一走 pause + 固定兜底话术 + 捞人。
            reason = f"tool_agent_error:{exc.__class__.__name__}"
            self._record_trace(
                inbound,
                started=time.perf_counter(),
                steps=[
                    TraceStep(
                        step=1,
                        kind="error",
                        summary=f"工具 Agent 异常: {exc.__class__.__name__}",
                        ok=False,
                    )
                ],
                escalated=True,
                escalation_reason=reason,
            )
            return await self._escalate(inbound, reason=reason)
        trace = result.trace
        if result.escalated:
            if self._trace_store is not None:
                self._trace_store.record(trace)
            # 若由 request_human_takeover 工具已触发过捞人通知，避免重复刷群
            # 只有“工具调用成功且通知确实送达”才抑制补发；否则必须补发捞人通知。
            already_notified = any(
                s.tool_name == "request_human_takeover"
                and s.ok
                and s.summary.startswith("通知已送达")
                for s in trace.steps
            )
            return await self._escalate(
                inbound,
                reason=result.escalation_reason or "tool_agent_escalated",
                notify=not already_notified,
            )

        reply, requested_images = extract_image_directives(result.reply)
        guard = check_reply(reply, max_chars=self._settings.max_reply_chars)
        if not guard.ok:
            reason = "guard:" + ",".join(v.value for v in guard.violations)
            trace.guard_blocked = True
            trace.guard_reasons.extend(guard.reasons)
            trace.escalated = True
            trace.escalation_reason = reason
            if self._trace_store is not None:
                self._trace_store.record(trace)
            return await self._escalate(inbound, reason=reason)

        if not self._allow_auto_reply():
            return self._rate_limited(inbound)
        outcome = await self._send(inbound, reply, OutcomeStatus.REPLIED, item_id=resolved_item_id)
        if self._trace_store is not None:
            self._trace_store.record(trace)
        if requested_images and resolved_item_id:
            await self._send_item_images(inbound, resolved_item_id, requested_images)
        return outcome

    def _record_trace(
        self,
        inbound: InboundMessage,
        *,
        started: float,
        steps: list[TraceStep],
        matched_rules: list[str] | None = None,
        guard_blocked: bool = False,
        guard_reasons: list[str] | None = None,
        escalated: bool = False,
        escalation_reason: str = "",
    ) -> None:
        if self._trace_store is None:
            return
        try:
            umo = format_umo("xianyu_default", "buyer", inbound.buyer_id)
        except ValueError:
            return
        self._trace_store.record(
            AgentTrace(
                umo=umo,
                event_id=inbound.msg_id,
                matched_rules=matched_rules or [],
                steps=steps,
                guard_blocked=guard_blocked,
                guard_reasons=guard_reasons or [],
                escalated=escalated,
                escalation_reason=escalation_reason,
                total_ms=int((time.perf_counter() - started) * 1000),
            )
        )

    def _allow_auto_reply(self) -> bool:
        """尝试占用一次自动回复额度；超过上限返回 False（由调用方走 _rate_limited）。"""
        return self._rate_limiter.try_acquire()

    def _rate_limited(self, inbound: InboundMessage) -> PipelineOutcome:
        self._log(
            "reply.skipped",
            inbound,
            result="rate_limited",
            summary=f"自动回复频率超过上限（{self._rate_limiter.limit} 条/分钟），本条不回复",
        )
        return PipelineOutcome(OutcomeStatus.RATE_LIMITED, reason="rate_limited")

    # ------------------------------------------------------------------ 生成
    def _resolve_item_id(self, inbound: InboundMessage) -> str | None:
        """定位当前对话的商品 ID：入站自带 > 文本跨商品唯一匹配 > ItemTracker 续接。"""
        if inbound.item_id:
            return inbound.item_id
        if self._items_kb is not None and inbound.text:
            matched = self._items_kb.match_item_in_text(inbound.text)
            if matched is not None:
                return matched
        if self._item_tracker is not None:
            return self._item_tracker.get(inbound.buyer_id)
        return None

    def _build_session_summary(self, session: BuyerSession) -> str:
        """合并持久化溢出摘要与超出 `session_history_limit` 的较早消息要点。"""
        limit = self._settings.session_history_limit
        older = session.messages[:-limit] if limit > 0 and len(session.messages) > limit else []
        summary = (
            compress_messages_to_summary(session.summary, older)
            if older
            else session.summary.strip()
        )
        memory = profile_memory(self._learning_store, session.buyer_id)
        return "\n".join(filter(None, (summary, memory)))

    async def _generate(
        self, inbound: InboundMessage, session: BuyerSession
    ) -> tuple[str, str | None]:
        turns: list[ChatTurn] = []
        summary_text = self._build_session_summary(session)
        if summary_text:
            turns.append(ChatTurn(role="user", content=f"[历史对话摘要]\n{summary_text}"))
        item_id = self._resolve_item_id(inbound)
        item = await self._channel.get_item_info(item_id) if item_id else None
        if item is not None:
            if self._items_kb is not None:
                self._items_kb.upsert_snapshot(item)
            turns.append(ChatTurn(role="user", content=_format_item(item)))
        if item_id and self._items_kb is not None:
            kb_record = self._items_kb.get_item(item_id)
            if kb_record is not None:
                kb_text = _format_item_knowledge(kb_record)
                if kb_text:
                    turns.append(ChatTurn(role="user", content=kb_text))
        if self._items_kb is not None:
            catalog = self._items_kb.catalog_summary()
            if catalog:
                turns.append(ChatTurn(role="user", content=catalog))
        last_human = session.last_human_reply
        if last_human is not None:
            # 真人接管过：把最近一条真人回复作为口径基准，避免自动回复与人工口径冲突
            turns.append(ChatTurn(role="user", content=_format_human_baseline(last_human)))
        recent_messages = list(session.recent(self._settings.session_history_limit))
        vision_on = self._settings.vision_understanding_enabled and bool(inbound.image_urls)
        for idx, message in enumerate(recent_messages):
            is_last_buyer = (
                vision_on and idx == len(recent_messages) - 1 and message.role is ChatRole.BUYER
            )
            attach_images = inbound.image_urls if is_last_buyer else ()
            turns.append(
                ChatTurn(
                    role="user" if message.role is ChatRole.BUYER else "assistant",
                    content=_format_message(message),
                    image_urls=attach_images,
                )
            )
        system = build_system_prompt(self._rules)
        if self._persona_registry is not None:
            umo = format_umo("xianyu_default", "buyer", inbound.buyer_id)
            system = self._persona_registry.compose_system_prompt(system, umo=umo)
        playbook_section = ""
        if self._playbook is not None:
            playbook_section = self._playbook.prompt_section(
                inbound.text, item_title=item.title if item is not None else ""
            )
            if playbook_section:
                system = f"{system}\n\n{playbook_section}"
        active_llm = self._vision_llm if (vision_on and self._vision_llm is not None) else self._llm
        reply = await active_llm.complete(system=system, turns=turns)
        return reply, item_id

    async def _send_item_images(
        self, inbound: InboundMessage, item_id: str, image_ids: list[str]
    ) -> None:
        """按 LLM 命中的图片 ID 调用通道发图端口，发图失败只记审计不打断文本回复。"""
        if self._items_kb is None:
            return
        send_fn = getattr(self._channel, "send_local_image", None)
        for image_id in image_ids:
            async with self._machine.buyer_lock(inbound.buyer_id):
                fresh = await self._machine.get(inbound.buyer_id)
                if not self._can_send(fresh):
                    self._log(
                        "reply.image.skipped",
                        inbound,
                        result=fresh.state.value,
                        summary="发图前会话已暂停/关闭，丢弃商品图",
                    )
                    return
                found = self._items_kb.get_image_file(item_id, image_id)
                if found is None:
                    continue
                image_path, image_rec = found
                if not callable(send_fn):
                    self._log(
                        "reply.image.failed",
                        inbound,
                        result="unsupported",
                        summary=f"通道不支持本地发图: {image_id}",
                        extra={"item_id": item_id, "image_id": image_id},
                    )
                    continue
                job = await self._recovery.prepare(
                    inbound.buyer_id,
                    inbound.msg_id,
                    "image",
                    {**self._inbound_payload(inbound), "item_id": item_id, "image_id": image_id},
                    part=image_id,
                )
                if job["state"] != "pending":
                    continue
                await self._recovery.update(job["id"], "sending")
                try:
                    remote_id = await send_fn(
                        inbound.buyer_id, image_path, public_url=image_rec.public_url
                    )
                    await self._recovery.update(job["id"], "confirmed")
                    preview_url = image_rec.public_url or f"/api/items/{item_id}/images/{image_id}"
                    img_summary = f"[商品图片] {image_rec.send_note or image_id}"
                    await self._append_unlocked(
                        inbound.buyer_id,
                        img_summary,
                        str(remote_id),
                        item_id=item_id,
                        image_urls=(preview_url,),
                    )
                    self._record_journal(
                        inbound,
                        role="agent",
                        text=img_summary,
                        kind="image",
                        item_id=item_id,
                        image_urls=(preview_url,),
                        msg_id=str(remote_id),
                    )
                    self._log(
                        "reply.image.sent",
                        inbound,
                        result="ok",
                        summary=f"已发送商品图 {image_id}（{image_rec.send_note[:30]}）",
                        extra={
                            "item_id": item_id,
                            "image_id": image_id,
                            "remote_msg_id": str(remote_id),
                        },
                    )
                except Exception as exc:  # 发图失败绝不回滚已发出的文本回复
                    await self._recovery.update(job["id"], "unknown", reason="send_unconfirmed")
                    self._log(
                        "reply.image.failed",
                        inbound,
                        result="error",
                        summary=f"发图失败 {image_id}: {exc}"[:SUMMARY_LIMIT],
                        extra={"item_id": item_id, "image_id": image_id},
                    )
            if (await self._recovery.get(job["id"]) or {}).get("state") == "unknown":
                await self._hold_delivery(inbound, reason="image_unconfirmed")
                return

    # ------------------------------------------------------------------ 监控
    async def _observe_monitor(self, inbound: InboundMessage) -> None:
        """把入站消息交给经营侧监控；任何监控异常只记审计，不影响回复链路。"""
        if self._monitor is None:
            return
        try:
            await self._monitor.observe(
                buyer_id=inbound.buyer_id,
                buyer_nick=inbound.buyer_nick,
                msg_id=inbound.msg_id,
                text=inbound.text,
                item_id=inbound.item_id,
            )
        except Exception as exc:  # 监控是旁路能力，绝不允许拖垮主链路
            self._log(
                "monitor.error",
                inbound,
                result="error",
                summary=f"{type(exc).__name__}: {exc}"[:SUMMARY_LIMIT],
            )

    # ------------------------------------------------------------------ 发送
    async def _send(
        self,
        inbound: InboundMessage,
        text: str,
        status: OutcomeStatus,
        *,
        item_id: str | None = None,
    ) -> PipelineOutcome:
        if not check_reply(text, max_chars=self._settings.max_reply_chars).ok:
            return await self._escalate(inbound, reason="fixed_reply_guard")
        chunks = (
            MessageChain.from_text(text).split_text_chunks(max_chunks=3)
            if self._settings.humanlike_split_reply_enabled
            else (text,)
        )
        if not chunks:
            chunks = (text,)
        target_item_id = item_id if item_id is not None else inbound.item_id
        # 每条 chunk 单独加锁：LLM 调用等长耗时工作不持锁；发送与 append 在锁内
        # 原子完成，pause 拿到同一把锁后即可可靠阻止后续发送。
        jobs = [
            await self._recovery.prepare(
                inbound.buyer_id,
                inbound.msg_id,
                "text",
                {**self._inbound_payload(inbound), "text": chunk, "item_id": target_item_id},
                part=str(index),
            )
            for index, chunk in enumerate(chunks)
        ]
        for chunk, job in zip(chunks, jobs, strict=True):
            failed = False
            async with self._machine.buyer_lock(inbound.buyer_id):
                fresh = await self._machine.get(inbound.buyer_id)
                if not self._can_send(fresh):
                    await self._recovery.update(job["id"], "cancelled", reason="state_changed")
                    self._log(
                        "reply.skipped",
                        inbound,
                        result=fresh.state.value,
                        summary="发送前会话已暂停/关闭，丢弃候选回复",
                    )
                    return PipelineOutcome(
                        OutcomeStatus.PAUSED_SKIPPED
                        if fresh.state is SessionState.PAUSED
                        else OutcomeStatus.CLOSED_SKIPPED
                    )
                delay = self._typing_delay(chunk)
                if delay > 0:
                    await self._sleep(delay)
                if job["state"] == "confirmed":
                    continue
                if job["state"] != "pending":
                    return PipelineOutcome(OutcomeStatus.DELIVERY_PENDING, reason="needs_review")
                await self._recovery.update(job["id"], "sending")
                try:
                    remote_id = await self._channel.send_reply(inbound, chunk)
                except Exception:
                    await self._recovery.update(job["id"], "unknown", reason="send_unconfirmed")
                    failed = True
                else:
                    await self._recovery.update(job["id"], "confirmed")
                    await self._append_unlocked(
                        inbound.buyer_id, chunk, remote_id, item_id=target_item_id
                    )
            if failed:
                await self._hold_delivery(inbound, reason="send_unconfirmed")
                return PipelineOutcome(OutcomeStatus.DELIVERY_PENDING, reason="send_unconfirmed")
            self._record_journal(
                inbound,
                role="agent",
                text=chunk,
                kind="reply",
                item_id=target_item_id,
                msg_id=remote_id,
            )
            self._log(
                "reply.sent",
                inbound,
                result="ok",
                summary=_summarize(chunk),
                extra={
                    "remote_msg_id": remote_id,
                    "mode": status.value,
                    "typing_delay_ms": str(int(delay * 1000)),
                },
            )
        await self._report_reply(inbound, text, mode=status.value)
        return PipelineOutcome(status, reply=text)

    async def _report_reply(self, inbound: InboundMessage, text: str, *, mode: str) -> None:
        """把闲鱼回复摘要汇报到 QQ 群；失败静默，不影响主链路。"""
        if self._reporter is None:
            return
        try:
            await self._reporter.send_reply_report(
                ReplyReportNotice(
                    channel="xianyu",
                    target_ref=inbound.buyer_id,
                    text=_summarize(text),
                    actor="agent",
                    mode=mode,
                )
            )
        except Exception:
            return

    def _typing_delay(self, text: str) -> float:
        """按字符数模拟打字时间（秒）：ms/字 × 字数，再按上下限钳制。"""
        cfg = self._settings
        if not cfg.humanlike_typing_enabled:
            return 0.0
        raw_ms = len(text) * max(cfg.humanlike_ms_per_char, 0)
        bounded = min(max(raw_ms, cfg.humanlike_min_delay_ms), cfg.humanlike_max_delay_ms)
        return max(bounded, 0) / 1000.0

    async def _escalate(
        self, inbound: InboundMessage, *, reason: str, notify: bool = True
    ) -> PipelineOutcome:
        """只允许本轮发起的接管发送一次兜底；人工接管永不被覆盖。"""
        sent = False
        remote_id = ""
        async with self._machine.buyer_lock(inbound.buyer_id):
            fresh = await self._machine.get(inbound.buyer_id)
            turn = current_turn.get()
            own_pause = (
                turn is not None
                and fresh.state is SessionState.PAUSED
                and fresh.paused_by == "agent"
                and fresh.pause_event_id == inbound.msg_id
                and fresh.control_version == turn.version + 1
            )
            if not self._can_send(fresh) and not own_pause:
                return PipelineOutcome(
                    OutcomeStatus.CLOSED_SKIPPED
                    if fresh.state is SessionState.CLOSED
                    else OutcomeStatus.PAUSED_SKIPPED
                )
            if not own_pause:
                await self._machine.pause(
                    inbound.buyer_id, reason=reason, actor="agent", event_id=inbound.msg_id
                )
            job = await self._recovery.prepare(
                inbound.buyer_id,
                inbound.msg_id,
                "fallback",
                {**self._inbound_payload(inbound), "text": ESCALATION_REPLY},
            )
            if (
                job["state"] == "pending"
                and check_reply(ESCALATION_REPLY, max_chars=self._settings.max_reply_chars).ok
            ):
                await self._recovery.update(job["id"], "sending")
                try:
                    remote_id = await self._channel.send_reply(inbound, ESCALATION_REPLY)
                except Exception:
                    await self._recovery.update(job["id"], "unknown", reason="send_unconfirmed")
                else:
                    await self._recovery.update(job["id"], "confirmed")
                    await self._append_unlocked(
                        inbound.buyer_id, ESCALATION_REPLY, remote_id, item_id=inbound.item_id
                    )
                    sent = True
        if sent:
            self._record_journal(
                inbound,
                role="agent",
                text=ESCALATION_REPLY,
                kind="escalation",
                item_id=inbound.item_id,
                msg_id=remote_id,
            )
        self._log(
            "agent.escalated",
            inbound,
            result="paused",
            summary=reason,
            extra={"reply": ESCALATION_REPLY, "remote_msg_id": remote_id},
        )
        if notify:
            await self._notify_escalation(inbound, reason=reason)
        return PipelineOutcome(
            OutcomeStatus.ESCALATED, reply=ESCALATION_REPLY if sent else None, reason=reason
        )

    def _can_send(self, session: BuyerSession) -> bool:
        turn = current_turn.get()
        return session.state is SessionState.AUTO and (
            turn is None or session.control_version == turn.version
        )

    @staticmethod
    def _inbound_payload(inbound: InboundMessage) -> dict[str, object]:
        return {
            "msg_id": inbound.msg_id,
            "buyer_id": inbound.buyer_id,
            "buyer_nick": inbound.buyer_nick,
            "text": inbound.text,
            "item_id": inbound.item_id,
            "image_urls": list(inbound.image_urls),
        }

    async def _hold_delivery(self, inbound: InboundMessage, *, reason: str) -> None:
        async with self._machine.buyer_lock(inbound.buyer_id):
            fresh = await self._machine.get(inbound.buyer_id)
            if self._can_send(fresh):
                await self._machine.pause(
                    inbound.buyer_id, reason=reason, actor="agent", event_id=inbound.msg_id
                )
        self._log("delivery.review", inbound, result="unknown", summary=reason)
        await self._notify_escalation(inbound, reason=reason)

    # ------------------------------------------------------------------ 通知
    async def _notify_customization(self, inbound: InboundMessage) -> None:
        await self._queue_notice(inbound, kind="customization")

    async def _notify_escalation(self, inbound: InboundMessage, *, reason: str) -> None:
        await self._queue_notice(inbound, kind="escalation", reason=reason)

    async def _queue_notice(self, inbound: InboundMessage, *, kind: str, reason: str = "") -> None:
        job = await self._recovery.prepare(
            inbound.buyer_id,
            inbound.msg_id,
            "notice",
            {**self._inbound_payload(inbound), "reason": reason},
            part=kind,
        )
        await self._send_notice(job)

    async def _send_notice(self, job: dict[str, Any]) -> None:
        async with self._notice_lock:
            fresh = await self._recovery.get(str(job["id"]))
            if (not fresh or fresh["state"] not in {"pending", "unknown"}
                    or fresh["attempts"] >= 3):
                return
            payload = fresh["payload"]
            await self._recovery.update(fresh["id"], "sending")
            delivered = False
            try:
                async with asyncio.timeout(10):
                    if self._notifier is not None:
                        if fresh["part"] == "customization":
                            delivered = await self._notifier.send_customization(
                                CustomizationNotice(
                                    buyer_id=fresh["buyer_id"],
                                    buyer_nick=payload["buyer_nick"],
                                    text=payload["text"],
                                    item_id=payload["item_id"],
                                    image_urls=tuple(payload["image_urls"]),
                                    msg_id=fresh["msg_id"],
                                )
                            )
                        else:
                            delivered = await self._notifier.send_escalation(
                                EscalationNotice(
                                    buyer_id=fresh["buyer_id"],
                                    buyer_nick=payload["buyer_nick"],
                                    reason=payload.get("reason", "needs_review"),
                                    last_message=payload["text"],
                                    item_id=payload["item_id"],
                                    msg_id=fresh["msg_id"],
                                )
                            )
            except Exception:
                delivered = False
            await self._recovery.update(
                fresh["id"],
                "confirmed" if delivered else "pending",
                reason="" if delivered else "notification_unconfirmed",
            )
            if not delivered:
                self._audit.write(
                    AuditEntry(
                        event="notify.pending",
                        actor="agent",
                        target=fresh["buyer_id"],
                        msg_id=fresh["msg_id"],
                        summary="通知未确认，已登记补偿任务",
                        result="pending",
                        extra={"job_id": fresh["id"]},
                    )
                )

    async def recover_pending(self) -> None:
        """启动恢复先暂停未完成轮次，再启动消费者；从不盲目重发买家消息。"""
        await self._recovery.recover_interrupted()
        for job in await self._recovery.list():
            if job["kind"] == "notice":
                continue
            payload = job["payload"]
            inbound = InboundMessage(
                msg_id=job["msg_id"],
                buyer_id=job["buyer_id"],
                buyer_nick=payload.get("buyer_nick", ""),
                text="",
            )
            async with self._machine.buyer_lock(inbound.buyer_id):
                fresh = await self._machine.get(inbound.buyer_id)
                if fresh.state is SessionState.AUTO:
                    await self._machine.pause(
                        inbound.buyer_id, reason="delivery_recovery", actor="agent"
                    )
            await self._queue_notice(inbound, kind="escalation", reason="delivery_recovery")

    async def stage_inbound(self, inbound: InboundMessage) -> None:
        await self._recovery.prepare(
            inbound.buyer_id, inbound.msg_id, "turn", self._inbound_payload(inbound)
        )

    async def retry_notifications(self) -> None:
        for job in await self._recovery.list():
            if job["kind"] == "notice" and job["attempts"] < 3:
                await self._send_notice(job)

    async def retry_notification(self, job_id: str) -> None:
        job = await self._recovery.get(job_id)
        if job is not None and job["kind"] == "notice":
            await self._send_notice(job)

    # ------------------------------------------------------------------ 工具
    def _record_journal(
        self,
        inbound: InboundMessage,
        *,
        role: str,
        text: str,
        kind: str,
        item_id: str | None = None,
        image_urls: tuple[str, ...] = (),
        msg_id: str | None = None,
    ) -> None:
        if self._journal is None:
            return
        try:
            self._journal.record(
                buyer_id=inbound.buyer_id,
                role=role,
                text=text,
                kind=kind,
                buyer_nick=inbound.buyer_nick,
                item_id=item_id if item_id is not None else inbound.item_id,
                image_urls=image_urls,
                msg_id=msg_id,
            )
        except Exception as exc:  # 学习落盘失败不得打断主链路
            self._log(
                "learning.error",
                inbound,
                result="error",
                summary=f"{type(exc).__name__}: {exc}"[:SUMMARY_LIMIT],
            )

    async def _append(
        self,
        buyer_id: str,
        text: str,
        remote_id: str,
        *,
        item_id: str | None = None,
        image_urls: tuple[str, ...] = (),
    ) -> None:
        async with self._machine.buyer_lock(buyer_id):
            await self._append_unlocked(
                buyer_id, text, remote_id, item_id=item_id, image_urls=image_urls
            )

    async def _append_unlocked(
        self,
        buyer_id: str,
        text: str,
        remote_id: str,
        *,
        item_id: str | None = None,
        image_urls: tuple[str, ...] = (),
    ) -> None:
        """调用方已持有 buyer_lock 时使用的 append 实现。"""
        session = await self._machine.get(buyer_id)
        if item_id:
            session.remember_item(item_id)
        session.append(
            ChatMessage(
                role=ChatRole.AGENT,
                text=text,
                msg_id=remote_id,
                item_id=item_id,
                image_urls=image_urls,
            )
        )
        await self._store.save(session)

    def _log(
        self,
        event: str,
        inbound: InboundMessage,
        *,
        result: str,
        summary: str,
        extra: dict[str, str] | None = None,
    ) -> None:
        self._audit.write(
            AuditEntry(
                event=event,
                actor="agent",
                target=inbound.buyer_id,
                msg_id=inbound.msg_id,
                summary=summary,
                result=result,
                extra=extra or {},
            )
        )
