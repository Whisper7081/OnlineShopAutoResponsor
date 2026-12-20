"""用 LLM 把群里的自然语言管理请求解析成结构化动作。

边界（与 `core/intent.py` 的抽象对应）：
- 只做**意图解析**，不执行任何操作；执行权在指令派发层，且必须二次确认；
- 只有 `QQ_ADMIN_USER_IDS` 白名单成员的消息会被送到这里（由派发层把关）；
- 这里不是「客服回复规则」的一部分：客服回复的 system prompt 仍然只从
  `agent/reply-rules.md` 加载（AGENTS.md §5.5）；本模块的 prompt 只做意图映射；
- 输出必须是严格 JSON；解析失败一律降级为 `IntentKind.NONE`，绝不臆测动作。
"""

from __future__ import annotations

import json

from agent.llm import ChatTurn, LLMClient
from core.intent import (
    MAX_CONTENT_CHARS,
    QUOTED_BUYER_TARGET_PATTERN,
    IntentKind,
    ProposedAction,
)

#: 模型给的理解说明截断长度。
REASON_LIMIT = 120

#: 意图解析提示词：只允许映射到固定动作集，且禁止编造 buyer_id。
INTENT_SYSTEM_PROMPT = """你是电商客服团队的「群消息意图解析器」。
管理员在运营群（QQ / 企业微信 / 个人微信）里 @机器人 说了一句话——他不会记指令，
用日常说法提要求——你需要把它映射成一个结构化操作，
交给后端**先回显、再等管理员确认**。你只输出 JSON，不要输出任何解释。

允许的 kind：
- pause：暂停某个买家会话的自动回复
- resume：恢复某个买家会话的自动回复
- status：查询某个买家会话的状态
- reply：把一段话代发给闲鱼上的某个买家
- note：登记一段真人已经对某个买家说过的口径（不代发）
- none：这句话不是要对某个买家执行操作（闲聊、问机器人、信息不足、语义不清）

硬性规则：
1. buyer_id 必须从用户原话里**原样照抄**（可以是买家闲鱼昵称或数字/字母 ID），**绝对不得编造**；
   原话里没有可识别的买家昵称或 ID 时，一律给 none。
2. reply / note 的 content 是准备发给买家的原话；原话里没给出明确内容时给 none。
3. 否定的意愿（如「别暂停」「先不要恢复」）不要反向映射成该动作，给 none 或映射到正确的动作。
4. 只输出下面格式的 JSON，字段齐全：
{"kind":"pause","buyer_id":"12345","content":null,"reason":"管理员要求先停止自动回复"}
"""


class LLMIntentParser:
    """`IntentParser` 的 LLM 实现；解析失败不外抛，统一降级为 NONE。"""

    def __init__(self, llm: LLMClient, *, max_content_chars: int = MAX_CONTENT_CHARS) -> None:
        self._llm = llm
        self._max_content_chars = max(max_content_chars, 1)

    async def parse(self, text: str) -> ProposedAction:
        raw = await self._llm.complete(
            system=INTENT_SYSTEM_PROMPT,
            turns=[ChatTurn(role="user", content=text)],
        )
        return parse_intent_response(raw, max_content_chars=self._max_content_chars)


def _strip_code_fence(text: str) -> str:
    stripped = text.strip()
    if not stripped.startswith("```"):
        return stripped
    body = stripped.split("\n", 1)[1] if "\n" in stripped else ""
    if body.rstrip().endswith("```"):
        body = body.rstrip()[: -len("```")]
    return body.strip()


def _clip(text: str, limit: int) -> str:
    flat = " ".join(text.split())
    if len(flat) <= limit:
        return flat
    return flat[: max(limit - 1, 0)] + "…"


def parse_intent_response(
    raw: str, *, max_content_chars: int = MAX_CONTENT_CHARS
) -> ProposedAction:
    """把模型输出解析成 `ProposedAction`；任何异常输入都返回 NONE（不猜动作）。"""
    payload_text = _strip_code_fence(raw)
    try:
        payload = json.loads(payload_text)
    except (TypeError, ValueError):
        return ProposedAction(IntentKind.NONE, reason="模型未返回合法 JSON")
    if not isinstance(payload, dict):
        return ProposedAction(IntentKind.NONE, reason="模型返回的不是 JSON 对象")

    kind_raw = str(payload.get("kind") or "").strip().lower()
    if kind_raw not in {kind.value for kind in IntentKind}:
        return ProposedAction(IntentKind.NONE, reason=f"未知动作：{kind_raw or '空'}")

    kind = IntentKind(kind_raw)
    reason = _clip(str(payload.get("reason") or ""), REASON_LIMIT)
    if kind is IntentKind.NONE:
        return ProposedAction(kind, reason=reason or "没有识别出可执行的操作")

    buyer_id = str(payload.get("buyer_id") or "").strip()
    if not QUOTED_BUYER_TARGET_PATTERN.match(buyer_id):
        return ProposedAction(IntentKind.NONE, reason="缺少或非法的买家昵称 / buyer_id")

    content: str | None = None
    if kind in (IntentKind.REPLY, IntentKind.NOTE):
        content = _clip(str(payload.get("content") or ""), max_content_chars)
        if not content:
            return ProposedAction(IntentKind.NONE, reason="缺少要发送的内容")
    return ProposedAction(kind=kind, buyer_id=buyer_id, content=content, reason=reason)
