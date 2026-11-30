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

from dataclasses import dataclass
from enum import StrEnum

from agent.guard import check_reply
from agent.llm import ChatTurn, LLMClient, LLMError
from agent.rules import ReplyRules, build_system_prompt
from config import Settings
from core.audit import AuditEntry, AuditSink
from session.machine import SessionMachine
from session.models import BuyerSession, ChatMessage, ChatRole, SessionState
from session.store import SessionStore
from xianyu.protocol import InboundMessage, ItemInfo, XianyuChannel

ESCALATION_REPLY = "稍等，我帮您确认一下"
CUSTOMIZATION_REPLY = "图片已收到，我们会尽快确认并联系您。"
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
    ) -> None:
        self._settings = settings
        self._channel = channel
        self._store = store
        self._machine = machine
        self._rules = rules
        self._llm = llm
        self._audit = audit

    # ------------------------------------------------------------------ 入口
    async def handle(self, inbound: InboundMessage) -> PipelineOutcome:
        session = await self._machine.get(inbound.buyer_id)

        if session.state is SessionState.CLOSED:
            self._log("message.skipped", inbound, result="closed", summary="会话已关闭")
            return PipelineOutcome(OutcomeStatus.CLOSED_SKIPPED)

        if any(message.msg_id == inbound.msg_id for message in session.messages):
            self._log("message.duplicate", inbound, result="duplicate", summary="重复消息已忽略")
            return PipelineOutcome(OutcomeStatus.DUPLICATE)

        if session.state is SessionState.PAUSED:
            await self._machine.record_inbound(inbound)
            self._log("reply.skipped", inbound, result="paused", summary="真人接管中，只记录不回复")
            return PipelineOutcome(OutcomeStatus.PAUSED_SKIPPED)

        session = await self._machine.record_inbound(inbound)

        if inbound.wants_customization:
            # 定制订单：固定话术，不承诺价格/交期；QQ 群转发在 P1 的通知层接入
            return await self._send(
                inbound, CUSTOMIZATION_REPLY, OutcomeStatus.CUSTOMIZATION_FORWARDED
            )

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
        turns.extend(
            ChatTurn(role="user", content=_format_message(message))
            for message in session.recent(self._settings.session_history_limit)
        )
        return await self._llm.complete(system=build_system_prompt(self._rules), turns=turns)

    # ------------------------------------------------------------------ 发送
    async def _send(
        self, inbound: InboundMessage, text: str, status: OutcomeStatus
    ) -> PipelineOutcome:
        remote_id = await self._channel.send_reply(inbound, text)
        await self._append(inbound.buyer_id, text, remote_id)
        self._log(
            "reply.sent",
            inbound,
            result="ok",
            summary=_summarize(text),
            extra={"remote_msg_id": remote_id, "mode": status.value},
        )
        return PipelineOutcome(status, reply=text)

    async def _escalate(self, inbound: InboundMessage, *, reason: str) -> PipelineOutcome:
        """护栏拦截或 LLM 失败：先暂停自动回复（人工接管），再发固定话术。"""
        await self._machine.pause(inbound.buyer_id, reason=reason, actor="agent")
        remote_id = await self._channel.send_reply(inbound, ESCALATION_REPLY)
        await self._append(inbound.buyer_id, ESCALATION_REPLY, remote_id)
        self._log(
            "agent.escalated",
            inbound,
            result="paused",
            summary=reason,
            extra={"reply": ESCALATION_REPLY, "remote_msg_id": remote_id},
        )
        return PipelineOutcome(OutcomeStatus.ESCALATED, reply=ESCALATION_REPLY, reason=reason)

    # ------------------------------------------------------------------ 工具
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
