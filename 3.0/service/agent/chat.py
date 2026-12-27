"""QQ 群内 LLM 答疑（内部运营群问答，不是买家客服）。

边界：
- system prompt 仍以 `agent/reply-rules.md` 为底座（AGENTS.md §5.5 的约束），
  再追加「内部运营群」角色说明；不另起一套客服规则；
- 可选地按问句里的 buyer_id **只读**加载买家上下文（`core.context`），
  上下文与回答都不写回买家会话；
- 输出必须过 `check_reply` 护栏（价格/交期/绝对化/隐私/线下交易…），
  不通过就降级为固定话术，绝不外发；
- 长度受 `QQ_CHAT_MAX_CHARS` 限制。
"""

from __future__ import annotations

import re
from typing import cast

from agent.guard import check_reply
from agent.llm import ChatTurn, LLMClient
from agent.rules import ReplyRules, build_system_prompt
from core.context import BuyerContext, BuyerContextProvider

#: 护栏拦截或模型不可用时的兜底话术（不承诺任何履约条件）。
CHAT_FALLBACK = "这个我确认不了，建议直接问运营或查后台数据；我不做价格/交期类承诺。"

#: 追加给内部群的回答要求；`{max_chars}` 由构造时填入。
GROUP_CHAT_APPENDIX = """

## 内部运营群模式
你现在在内部运营群里回答同事的问题，不是在和买家对话。额外要求：
- 直接给结论或建议，回答不超过 {max_chars} 字；
- 看不到的数据（订单状态、物流、销量、库存等）一律说不知道，并提示去哪里查，禁止编造；
- 如果给了你「买家上下文」，只能依据其中的内容回答，不得编造上下文之外的信息；
- 不承诺价格、交期、退款责任；
- 不索要买家隐私信息，不引导脱离平台交易；
- 不要复述客服话术模板，不要寒暄。
"""

#: 从问句里提取 buyer_id 的启发式：长度 ≥6、且至少 4 位数字（闲鱼 buyer_id 通常是长数字串）。
_BUYER_TOKEN: re.Pattern[str] = re.compile(r"[A-Za-z0-9_.@-]{6,64}")

#: 上下文里角色的中文名。
_ROLE_NAMES = {"buyer": "买家", "agent": "客服(自动)", "human": "客服(真人)"}


def _truncate(text: str, limit: int) -> str:
    cleaned = text.strip()
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[: max(limit - 1, 0)] + "…"


def extract_buyer_id(question: str) -> str | None:
    """从问句里猜 buyer_id；猜不到就不加载上下文（绝不编造）。"""
    tokens = cast("list[str]", _BUYER_TOKEN.findall(question))
    for token in tokens:
        if sum(char.isdigit() for char in token) >= 4:
            return token
    return None


def format_context_block(context: BuyerContext) -> str:
    """把只读上下文拼成提示词片段；标注「内部只读，不要复述给买家」。"""
    if context.pause_reason:
        state = f"{context.state}（原因：{context.pause_reason}）"
    else:
        state = context.state
    lines = [
        "[买家上下文]（内部只读数据，来自闲鱼客服会话；不要原样复述给买家）",
        f"buyer_id：{context.buyer_id}",
        f"当前状态：{state}",
    ]
    if context.item_id:
        lines.append(f"商品ID：{context.item_id}")
    if context.item_title:
        lines.append(f"商品标题：{context.item_title}")
    if context.last_human_reply:
        lines.append(f"最近真人口径：{context.last_human_reply}")
    if context.recent_messages:
        lines.append("最近消息：")
        lines.extend(
            f"- {_ROLE_NAMES.get(role, role)}：{text}" for role, text in context.recent_messages
        )
    return "\n".join(lines)


class GroupChatResponder:
    """`core.chat.ChatResponder` 的 LLM 实现。"""

    def __init__(
        self,
        *,
        llm: LLMClient,
        rules: ReplyRules,
        max_chars: int = 300,
        context_provider: BuyerContextProvider | None = None,
    ) -> None:
        self._llm = llm
        self._rules = rules
        self._max_chars = max(max_chars, 20)
        self._context_provider = context_provider
        self._system_prompt = build_system_prompt(rules) + GROUP_CHAT_APPENDIX.format(
            max_chars=self._max_chars
        )

    @property
    def context_enabled(self) -> bool:
        return self._context_provider is not None

    def replace_rules(self, rules: ReplyRules) -> None:
        """热重载回复规则时同步刷新内部群问答的 system prompt。"""
        self._rules = rules
        self._system_prompt = build_system_prompt(rules) + GROUP_CHAT_APPENDIX.format(
            max_chars=self._max_chars
        )

    async def answer(self, question: str) -> str:
        turns: list[ChatTurn] = []
        context_block = await self._load_context_block(question)
        if context_block is not None:
            turns.append(ChatTurn(role="user", content=context_block))
        turns.append(ChatTurn(role="user", content=question))

        raw = await self._llm.complete(system=self._system_prompt, turns=turns)
        answer = _truncate(raw, self._max_chars)
        if not answer:
            return CHAT_FALLBACK
        guard = check_reply(answer, max_chars=self._max_chars)
        if not guard.ok:
            return CHAT_FALLBACK
        return answer

    async def _load_context_block(self, question: str) -> str | None:
        if self._context_provider is None:
            return None
        buyer_id = extract_buyer_id(question)
        if not buyer_id:
            return None
        try:
            context = await self._context_provider.load(buyer_id)
        except Exception:  # 上下文拿不到就按普通问答回答，不影响主流程
            return None
        if context is None or (context.is_empty() and context.item_title is None):
            return None
        return format_context_block(context)
