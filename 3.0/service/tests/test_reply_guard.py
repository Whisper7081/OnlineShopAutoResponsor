"""回复护栏测试：六类违规必须拦、两句固定话术必须放行、长度边界正确。"""

from __future__ import annotations

import pytest

from agent.guard import FIXED_PHRASES, GuardResult, Violation, check_reply

# 产品规则里另外写死的固定话术，同样不能被误伤
RULE_MANDATED_PHRASES: tuple[str, ...] = (
    "图片已收到，我们会尽快确认并联系您。",
    "这个我帮您确认一下",
    "我确认一下刚才的沟通，稍等",
    "这款是详情里写的材质，没有其他配件",
)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # PRICE_PROMISE
        ("这个可以给您便宜一点，给您少 20。", Violation.PRICE_PROMISE),
        ("现在下单包邮哦", Violation.PRICE_PROMISE),
        ("今天下单打八折", Violation.PRICE_PROMISE),
        ("最低价了，再优惠就亏了", Violation.PRICE_PROMISE),
        # DELIVERY_PROMISE
        ("48小时内发货", Violation.DELIVERY_PROMISE),
        ("明天一定安排发货", Violation.DELIVERY_PROMISE),
        ("保证三天内到货", Violation.DELIVERY_PROMISE),
        ("今天发出", Violation.DELIVERY_PROMISE),
        # ABSOLUTE_CLAIM
        ("这是全网最好的质量", Violation.ABSOLUTE_CLAIM),
        ("绝对没问题，100%满意", Violation.ABSOLUTE_CLAIM),
        ("保证好用，永久保修", Violation.ABSOLUTE_CLAIM),
        # PRIVACY_REQUEST
        ("麻烦发一下你的手机号", Violation.PRIVACY_REQUEST),
        ("方便留个电话吗", Violation.PRIVACY_REQUEST),
        ("收货地址告诉我一下", Violation.PRIVACY_REQUEST),
        # OFF_PLATFORM
        ("加个微信详聊", Violation.OFF_PLATFORM),
        ("可以线下转账，脱离平台交易", Violation.OFF_PLATFORM),
        ("加V说，扫码付款", Violation.OFF_PLATFORM),
        # REFUND_RESPONSIBILITY
        ("退款责任由我们承担，运费我们出", Violation.REFUND_RESPONSIBILITY),
        ("质量问题我们负责，可以退款", Violation.REFUND_RESPONSIBILITY),
        ("售后责任归属我来定", Violation.REFUND_RESPONSIBILITY),
    ],
)
def test_violation_detected(text: str, expected: Violation) -> None:
    result = check_reply(text)

    assert isinstance(result, GuardResult)
    assert result.ok is False
    assert expected in result.violations
    assert len(result.reasons) == len(result.violations)
    assert any("命中" in reason for reason in result.reasons), "reasons 必须含命中片段"


@pytest.mark.parametrize("text", list(FIXED_PHRASES) + list(RULE_MANDATED_PHRASES))
def test_fixed_phrases_are_allowed(text: str) -> None:
    result = check_reply(text)

    assert result.ok is True, f"固定话术被误伤: {text} -> {result.reasons}"
    assert result.violations == ()
    assert result.reasons == ()


def test_real_rules_fixed_phrase_allowed() -> None:
    """直接对齐产品规则文件里的两句固定话术。"""
    first = "价格已经是实价了，不接受议价哦。"
    second = "稍等，我帮您确认一下"

    assert check_reply(first).ok is True
    assert check_reply(second).ok is True
    assert FIXED_PHRASES == (first, second)


@pytest.mark.parametrize("text", ["", "   ", "\n\t  \n"])
def test_empty_reply_rejected(text: str) -> None:
    result = check_reply(text)

    assert result.ok is False
    assert result.violations == (Violation.EMPTY,)
    assert result.reasons == ("回复为空",)


def test_too_long_reply_rejected() -> None:
    result = check_reply("好" * 201)

    assert result.ok is False
    assert Violation.TOO_LONG in result.violations
    assert any("超长" in reason for reason in result.reasons)


def test_length_boundary_is_inclusive() -> None:
    """恰好等于 max_chars 视为合规，超出 1 个字符才拦。"""
    assert check_reply("好" * 200).ok is True
    assert check_reply("好" * 201).violations == (Violation.TOO_LONG,)


def test_custom_max_chars() -> None:
    assert check_reply("好的呀", max_chars=2).violations == (Violation.TOO_LONG,)
    assert check_reply("好的", max_chars=2).ok is True


def test_multiple_violations_collected() -> None:
    result = check_reply("今天下单包邮，明天一定发货，绝对没问题")

    assert result.ok is False
    assert set(result.violations) >= {
        Violation.PRICE_PROMISE,
        Violation.DELIVERY_PROMISE,
        Violation.ABSOLUTE_CLAIM,
    }
    assert len(result.reasons) == len(result.violations)


def test_benign_reply_passes() -> None:
    result = check_reply("这款是详情里写的实木材质，尺寸是 30x20cm，有需要可以看详情。")

    assert result.ok is True
    assert result.violations == ()
    assert result.reasons == ()


def test_first_only_flagged_as_superlative() -> None:
    """“第一”在普通叙述里（第一句/第一层）不能被当成绝对化用语误伤。"""
    assert check_reply("第一句回复就说明了材质。").ok is True
    assert check_reply("这是第一层牛皮，不是拼接的。").ok is True

    assert Violation.ABSOLUTE_CLAIM in check_reply("这是全网第一的质量").violations
    assert Violation.ABSOLUTE_CLAIM in check_reply("行业第一品牌").violations


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("这款可以给您便宜20元", Violation.PRICE_PROMISE),
        ("亲，加我vx：abc12345", Violation.OFF_PLATFORM),
        ("加我 V 聊细节", Violation.OFF_PLATFORM),
        ("微 信聊更方便", Violation.OFF_PLATFORM),
        ("绝 对是正品", Violation.ABSOLUTE_CLAIM),
        ("今天发，放心", Violation.DELIVERY_PROMISE),
        ("付款后48h内发货", Violation.DELIVERY_PROMISE),
        ("微\u200b信聊更方便", Violation.OFF_PLATFORM),
    ],
)
def test_normalized_variants_are_blocked(text: str, expected: Violation) -> None:
    """空格、全角/半角和零宽字符不能绕过护栏。"""
    result = check_reply(text)
    assert result.ok is False
    assert expected in result.violations
