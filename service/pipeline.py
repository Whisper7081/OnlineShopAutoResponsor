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
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from enum import StrEnum

from agent.context import ItemTracker
from agent.guard import check_reply
from agent.llm import ChatTurn, LLMClient, LLMError
from agent.rules import ReplyRules, build_system_prompt, extract_section
from config import Settings
from core.audit import AuditEntry, AuditSink
from core.learning import JournalSink
from core.notify import CustomizationNotice, EscalationNotice, Notifier
from learning.playbook import Playbook
from monitor.service import MonitorService
from session.machine import SessionMachine
from session.models import BuyerSession, ChatMessage, ChatRole, SessionState
from session.store import SessionStore
from xianyu.protocol import InboundMessage, ItemInfo, XianyuChannel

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
        item_tracker: ItemTracker | None = None,
        playbook: Playbook | None = None,
        journal: JournalSink | None = None,
        monitor: MonitorService | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._settings = settings
        self._channel = channel
        self._store = store
        self._machine = machine
        self._rules = rules
        self._llm = llm
        self._audit = audit
        self._notifier = notifier
        self._item_tracker = item_tracker
        self._playbook = playbook
        self._journal = journal
        self._monitor = monitor
        self._sleep = sleep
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
        session = await self._machine.get(inbound.buyer_id)
        # 记录“该买家最近一次说话关联的商品”，供群答疑只读上下文使用（不改会话状态机）
        if self._item_tracker is not None and inbound.item_id:
            self._item_tracker.remember(inbound.buyer_id, inbound.item_id)

        if session.state is SessionState.CLOSED:
            self._log("message.skipped", inbound, result="closed", summary="会话已关闭")
            return PipelineOutcome(OutcomeStatus.CLOSED_SKIPPED)

        if any(message.msg_id == inbound.msg_id for message in session.messages):
            self._log("message.duplicate", inbound, result="duplicate", summary="重复消息已忽略")
            return PipelineOutcome(OutcomeStatus.DUPLICATE)

        # 经营侧监控：只告警、不改会话状态；异常不得影响自动回复主链路
        await self._observe_monitor(inbound)

        self._record_journal(
            inbound,
            role="buyer",
            text=inbound.text or ("[图片]" if inbound.image_urls else "") or "[附件]",
            kind="customization" if inbound.wants_customization else "message",
        )

        if session.state is SessionState.PAUSED:
            await self._machine.record_inbound(inbound)
            self._log("reply.skipped", inbound, result="paused", summary="真人接管中，只记录不回复")
            return PipelineOutcome(OutcomeStatus.PAUSED_SKIPPED)

        session = await self._machine.record_inbound(inbound)

        if inbound.wants_customization:
            # 定制订单：固定话术（不承诺价格/交期）+ 转发人工群；通知失败不影响对买家的回复
            outcome = await self._send(
                inbound, self._customization_reply, OutcomeStatus.CUSTOMIZATION_FORWARDED
            )
            await self._notify_customization(inbound)
            return outcome

        try:
            reply = await self._generate(inbound, session)
        except LLMError as exc:
            return await self._escalate(inbound, reason=f"llm_error:{exc}")

        guard = check_reply(reply, max_chars=self._settings.max_reply_chars)
        if not guard.ok:
            reason = "guard:" + ",".join(violation.value for violation in guard.violations)
            return await self._escalate(inbound, reason=reason)

        return await self._send(inbound, reply, OutcomeStatus.REPLIED)

    # ------------------------------------------------------------------ 生成
    async def _generate(self, inbound: InboundMessage, session: BuyerSession) -> str:
        turns: list[ChatTurn] = []
        item = await self._channel.get_item_info(inbound.item_id) if inbound.item_id else None
        if item is not None:
            turns.append(ChatTurn(role="user", content=_format_item(item)))
        last_human = session.last_human_reply
        if last_human is not None:
            # 真人接管过：把最近一条真人回复作为口径基准，避免自动回复与人工口径冲突
            turns.append(ChatTurn(role="user", content=_format_human_baseline(last_human)))
        turns.extend(
            ChatTurn(
                role="user" if message.role is ChatRole.BUYER else "assistant",
                content=_format_message(message),
            )
            for message in session.recent(self._settings.session_history_limit)
        )
        system = build_system_prompt(self._rules)
        playbook_section = ""
        if self._playbook is not None:
            playbook_section = self._playbook.prompt_section(
                inbound.text, item_title=item.title if item is not None else ""
            )
            if playbook_section:
                system = f"{system}\n\n{playbook_section}"
        return await self._llm.complete(system=system, turns=turns)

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
        self, inbound: InboundMessage, text: str, status: OutcomeStatus
    ) -> PipelineOutcome:
        delay = self._typing_delay(text)
        if delay > 0:
            await self._sleep(delay)
        remote_id = await self._channel.send_reply(inbound, text)
        await self._append(inbound.buyer_id, text, remote_id)
        self._record_journal(inbound, role="agent", text=text, kind="reply")
        self._log(
            "reply.sent",
            inbound,
            result="ok",
            summary=_summarize(text),
            extra={
                "remote_msg_id": remote_id,
                "mode": status.value,
                "typing_delay_ms": str(int(delay * 1000)),
            },
        )
        return PipelineOutcome(status, reply=text)

    def _typing_delay(self, text: str) -> float:
        """按字符数模拟打字时间（秒）：ms/字 × 字数，再按上下限钳制。"""
        cfg = self._settings
        if not cfg.humanlike_typing_enabled:
            return 0.0
        raw_ms = len(text) * max(cfg.humanlike_ms_per_char, 0)
        bounded = min(max(raw_ms, cfg.humanlike_min_delay_ms), cfg.humanlike_max_delay_ms)
        return max(bounded, 0) / 1000.0

    async def _escalate(self, inbound: InboundMessage, *, reason: str) -> PipelineOutcome:
        """护栏拦截或 LLM 失败：先暂停自动回复（人工接管），再发固定话术，最后捞人。"""
        await self._machine.pause(inbound.buyer_id, reason=reason, actor="agent")
        remote_id = await self._channel.send_reply(inbound, ESCALATION_REPLY)
        await self._append(inbound.buyer_id, ESCALATION_REPLY, remote_id)
        self._record_journal(inbound, role="agent", text=ESCALATION_REPLY, kind="escalation")
        self._log(
            "agent.escalated",
            inbound,
            result="paused",
            summary=reason,
            extra={"reply": ESCALATION_REPLY, "remote_msg_id": remote_id},
        )
        await self._notify_escalation(inbound, reason=reason)
        return PipelineOutcome(OutcomeStatus.ESCALATED, reply=ESCALATION_REPLY, reason=reason)

    # ------------------------------------------------------------------ 通知
    async def _notify_customization(self, inbound: InboundMessage) -> None:
        """定制订单转发到人工群；通知异常只记审计，绝不影响对买家的回复。"""
        if self._notifier is None:
            return
        notice = CustomizationNotice(
            buyer_id=inbound.buyer_id,
            buyer_nick=inbound.buyer_nick,
            text=inbound.text,
            item_id=inbound.item_id,
            image_urls=inbound.image_urls,
            msg_id=inbound.msg_id,
        )
        try:
            await self._notifier.send_customization(notice)
        except Exception as exc:  # 通知通道故障不得打断主链路
            self._log(
                "notify.error",
                inbound,
                result="error",
                summary=f"customization: {type(exc).__name__}",
            )

    async def _notify_escalation(self, inbound: InboundMessage, *, reason: str) -> None:
        """捞人报告；通知异常只记审计，绝不影响已发出的兜底话术。"""
        if self._notifier is None:
            return
        notice = EscalationNotice(
            buyer_id=inbound.buyer_id,
            buyer_nick=inbound.buyer_nick,
            reason=reason,
            last_message=inbound.text,
            item_id=inbound.item_id,
            msg_id=inbound.msg_id,
        )
        try:
            await self._notifier.send_escalation(notice)
        except Exception as exc:  # 通知通道故障不得打断主链路
            self._log(
                "notify.error",
                inbound,
                result="error",
                summary=f"escalation: {type(exc).__name__}",
            )

    # ------------------------------------------------------------------ 工具
    def _record_journal(self, inbound: InboundMessage, *, role: str, text: str, kind: str) -> None:
        if self._journal is None:
            return
        try:
            self._journal.record(buyer_id=inbound.buyer_id, role=role, text=text, kind=kind)
        except Exception as exc:  # 学习落盘失败不得打断主链路
            self._log(
                "learning.error",
                inbound,
                result="error",
                summary=f"{type(exc).__name__}: {exc}"[:SUMMARY_LIMIT],
            )

    async def _append(self, buyer_id: str, text: str, remote_id: str) -> None:
        session = await self._machine.get(buyer_id)
        session.append(ChatMessage(role=ChatRole.AGENT, text=text, msg_id=remote_id))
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
