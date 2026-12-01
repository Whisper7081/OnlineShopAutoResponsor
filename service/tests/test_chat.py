"""群内 LLM 答疑测试：reply-rules 底座、护栏兜底、截断、买家上下文注入。"""

from __future__ import annotations

from collections.abc import Callable

import pytest

from agent.chat import (
    CHAT_FALLBACK,
    GroupChatResponder,
    extract_buyer_id,
    format_context_block,
)
from agent.llm import LLMError
from agent.rules import ReplyRules, load_reply_rules
from config import Settings
from core.context import BuyerContext
from tests.conftest import SAMPLE_RULES
from tests.fakes import FakeLLM


@pytest.fixture()
def rules(settings_factory: Callable[..., Settings]) -> ReplyRules:
    return load_reply_rules(settings_factory().reply_rules_path)


def test_extract_buyer_id_heuristics() -> None:
    assert extract_buyer_id("123456789 现在什么情况") == "123456789"
    assert extract_buyer_id("buyer12345 的会话呢") == "buyer12345"
    assert extract_buyer_id("2026 年这个类目怎么样") is None
    assert extract_buyer_id("这个商品能定制吗") is None


def test_format_context_block_contains_fields() -> None:
    context = BuyerContext(
        buyer_id="buyer-1",
        state="paused",
        pause_reason="agent_unsure",
        recent_messages=(("buyer", "能刻字吗"), ("human", "可以定制")),
        last_human_reply="可以定制",
        item_id="item-9",
        item_title="手工钱包",
    )

    block = format_context_block(context)

    assert "[买家上下文]" in block
    assert "buyer-1" in block
    assert "paused（原因：agent_unsure）" in block
    assert "item-9" in block
    assert "手工钱包" in block
    assert "最近真人口径：可以定制" in block
    assert "- 买家：能刻字吗" in block


async def test_answer_uses_reply_rules_as_base(rules: ReplyRules) -> None:
    llm = FakeLLM(["建议先确认定制细节再报价。"])
    responder = GroupChatResponder(llm=llm, rules=rules, max_chars=100)

    answer = await responder.answer("这个能定制吗")

    assert answer == "建议先确认定制细节再报价。"
    system, turns = llm.calls[0]
    assert SAMPLE_RULES in system
    assert "内部运营群模式" in system
    assert len(turns) == 1
    assert turns[0].content == "这个能定制吗"


async def test_answer_injects_buyer_context(rules: ReplyRules) -> None:
    class FakeProvider:
        async def load(self, buyer_id: str) -> BuyerContext | None:
            assert buyer_id == "123456789"
            return BuyerContext(
                buyer_id=buyer_id,
                state="paused",
                pause_reason="guard:price_commitment",
                recent_messages=(("buyer", "能便宜点吗"),),
                item_id="item-9",
                item_title="手工皮具钱包",
            )

    llm = FakeLLM(["建议先按商品详情说明，不降价。"])
    responder = GroupChatResponder(
        llm=llm, rules=rules, max_chars=100, context_provider=FakeProvider()
    )

    await responder.answer("123456789 现在什么情况")

    _, turns = llm.calls[0]
    assert len(turns) == 2
    assert "[买家上下文]" in turns[0].content
    assert "手工皮具钱包" in turns[0].content
    assert turns[1].content == "123456789 现在什么情况"
    assert responder.context_enabled is True


async def test_no_context_loaded_without_buyer_id(rules: ReplyRules) -> None:
    class ExplodingProvider:
        async def load(self, buyer_id: str) -> BuyerContext | None:
            raise AssertionError("没有 buyer_id 时不应加载上下文")

    llm = FakeLLM(["这是普通回答"])
    responder = GroupChatResponder(
        llm=llm, rules=rules, max_chars=100, context_provider=ExplodingProvider()
    )

    answer = await responder.answer("这个商品能定制吗")

    assert answer == "这是普通回答"
    _, turns = llm.calls[0]
    assert len(turns) == 1


async def test_guard_violation_returns_fallback(rules: ReplyRules) -> None:
    responder = GroupChatResponder(
        llm=FakeLLM(["保证明天发货，绝对没问题。"]), rules=rules, max_chars=100
    )

    assert await responder.answer("什么时候发货") == CHAT_FALLBACK


async def test_empty_answer_returns_fallback(rules: ReplyRules) -> None:
    responder = GroupChatResponder(llm=FakeLLM(["   "]), rules=rules, max_chars=100)

    assert await responder.answer("在吗") == CHAT_FALLBACK


async def test_answer_is_truncated(rules: ReplyRules) -> None:
    responder = GroupChatResponder(llm=FakeLLM(["长" * 500]), rules=rules, max_chars=100)

    answer = await responder.answer("随便说说")

    assert len(answer) <= 100
    assert answer.endswith("…")


async def test_llm_error_propagates(rules: ReplyRules) -> None:
    responder = GroupChatResponder(
        llm=FakeLLM([LLMError("upstream 502")]), rules=rules, max_chars=100
    )

    with pytest.raises(LLMError):
        await responder.answer("在吗")
