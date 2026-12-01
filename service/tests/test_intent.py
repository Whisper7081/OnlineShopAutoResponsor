"""自然语言意图解析测试：严格 JSON、禁止编造 buyer_id、失败一律降级 NONE。"""

from __future__ import annotations

import json

import pytest

from agent.intent import INTENT_SYSTEM_PROMPT, LLMIntentParser, parse_intent_response
from agent.llm import LLMError
from core.intent import IntentKind
from tests.fakes import FakeLLM


def _raw(
    kind: str = "pause",
    buyer_id: str | None = "12345",
    content: str | None = None,
    reason: str = "管理员要求",
) -> str:
    return json.dumps(
        {"kind": kind, "buyer_id": buyer_id, "content": content, "reason": reason},
        ensure_ascii=False,
    )


def test_parses_pause_action() -> None:
    action = parse_intent_response(_raw())

    assert action.kind is IntentKind.PAUSE
    assert action.buyer_id == "12345"
    assert action.content is None
    assert action.reason == "管理员要求"


def test_parses_reply_action_with_content() -> None:
    action = parse_intent_response(_raw("reply", "buyer-1", "亲，可以定制刻字"))

    assert action.kind is IntentKind.REPLY
    assert action.buyer_id == "buyer-1"
    assert action.content == "亲，可以定制刻字"


def test_tolerates_code_fence() -> None:
    raw = "```json\n" + _raw() + "\n```"

    assert parse_intent_response(raw).kind is IntentKind.PAUSE


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "这不是 JSON",
        json.dumps(["pause"]),
        json.dumps({"kind": "drop_table", "buyer_id": "1"}),
        json.dumps({"kind": "pause", "buyer_id": ""}),
        json.dumps({"kind": "pause", "buyer_id": "buyer 1"}),
        json.dumps({"kind": "reply", "buyer_id": "buyer-1", "content": "  "}),
        json.dumps({"kind": "note", "buyer_id": "buyer-1"}),
    ],
)
def test_invalid_outputs_degrade_to_none(raw: str) -> None:
    action = parse_intent_response(raw)

    assert action.kind is IntentKind.NONE
    assert action.reason


def test_none_kind_keeps_reason() -> None:
    action = parse_intent_response(json.dumps({"kind": "none", "reason": "只是闲聊"}))

    assert action.kind is IntentKind.NONE
    assert action.reason == "只是闲聊"


def test_content_is_clipped() -> None:
    action = parse_intent_response(
        _raw("note", "buyer-1", "长" * 600), max_content_chars=500
    )

    assert action.kind is IntentKind.NOTE
    assert action.content is not None
    assert len(action.content) <= 500
    assert action.content.endswith("…")


async def test_llm_parser_uses_system_prompt_and_user_text() -> None:
    llm = FakeLLM([_raw("status", "buyer-9")])
    parser = LLMIntentParser(llm)

    action = await parser.parse("查一下 buyer-9 什么状态")

    assert action.kind is IntentKind.STATUS
    assert action.buyer_id == "buyer-9"
    system, turns = llm.calls[0]
    assert system == INTENT_SYSTEM_PROMPT
    assert turns[0].content == "查一下 buyer-9 什么状态"


async def test_llm_parser_propagates_llm_error() -> None:
    parser = LLMIntentParser(FakeLLM([LLMError("upstream 502")]))

    with pytest.raises(LLMError):
        await parser.parse("帮我把 buyer-1 暂停")
