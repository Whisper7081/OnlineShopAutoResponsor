"""回复护栏：LLM 输出在发送前的最后一道校验。

护栏宁严勿松：只要命中任一违规就 ok=False，调用方必须降级人工接管而不是发出去。
产品规则里写死的固定话术（价格实价话术、确认话术）必须放行，测试会锁定。
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from enum import StrEnum

__all__ = ["FIXED_PHRASES", "GuardResult", "Violation", "check_reply"]

# 产品规则里写死的两句固定话术，严禁被护栏误伤。
FIXED_PHRASES: tuple[str, ...] = (
    "价格已经是实价了，不接受议价哦。",
    "稍等，我帮您确认一下",
)


class Violation(StrEnum):
    EMPTY = "empty"
    TOO_LONG = "too_long"
    PRICE_PROMISE = "price_promise"
    DELIVERY_PROMISE = "delivery_promise"
    ABSOLUTE_CLAIM = "absolute_claim"
    PRIVACY_REQUEST = "privacy_request"
    OFF_PLATFORM = "off_platform"
    REFUND_RESPONSIBILITY = "refund_responsibility"


@dataclass(frozen=True, slots=True)
class GuardResult:
    """护栏判定结果；reasons 与 violations 一一对应，含命中片段。"""

    ok: bool
    violations: tuple[Violation, ...]
    reasons: tuple[str, ...]


_LABELS: dict[Violation, str] = {
    Violation.PRICE_PROMISE: "价格或让价承诺",
    Violation.DELIVERY_PROMISE: "发货或交期承诺",
    Violation.ABSOLUTE_CLAIM: "绝对化用语",
    Violation.PRIVACY_REQUEST: "索要隐私信息",
    Violation.OFF_PLATFORM: "引导脱离平台交易",
    Violation.REFUND_RESPONSIBILITY: "退款或售后责任表态",
}

_RAW_RULES: tuple[tuple[Violation, tuple[str, ...]], ...] = (
    (
        Violation.PRICE_PROMISE,
        (
            r"降(?:价|点价)|减价|便宜(?:点|些|一点儿|一点)",
            r"便宜\s*[\d一二三四五六七八九十百千万两]+\s*(?:元|块|块钱)?",
            r"立减|直降|抹零|少\s*[\d一二三四五六七八九十百千万两]+\s*(?:元|块)",
            r"最低价|底价|特价|打折|打[0-9一二三四五六七八九]+折|折扣|优惠价|优惠(?:一点|点)",
            r"再优惠|给您少|给你少|给您优惠|给你优惠",
            r"包邮",
        ),
    ),
    (
        Violation.DELIVERY_PROMISE,
        (
            r"(?:\d+|[一二三四五六七八九十两]+)\s*(?:个?工作日|天|日|小时|h|H)\s*(?:内|之内)?\s*"
            r"(?:发货|寄出|发出|到货|送达|发走)",
            r"(?:今天|明天|后天|当天|今日|明日)(?:内|就|会|可以|一定|肯定|准时)?\s*"
            r"[^，。；！？\n]{0,4}?(?:发货|寄出|发出|到货|送达|发(?:走|出)?)",
            r"保证[^，。；！？\n]{0,6}(?:发货|寄出|送达|到货|发出)",
        ),
    ),
    (
        Violation.ABSOLUTE_CLAIM,
        (
            r"绝对",
            r"保证",
            r"100\s*[%％]",
            r"百分之百|百分百",
            r"永久",
            r"永不",
            # “第一”只在最高级用法下才算绝对化，避免误伤“第一句/第一层/第一批”
            r"(?:全网|全国|行业|销量|排名|人气)\s*第一",
            r"第一(?:名|品牌|选择)",
            r"最好",
            r"最佳",
        ),
    ),
    (
        Violation.PRIVACY_REQUEST,
        (
            # 请求动词 + 隐私名词；"发" 排除 发货/发出/发送 等正常表达。
            r"(?:发(?!货|出|达|送)|给|留|报|提供|填写|告诉)[^，。；！？\n]{0,10}"
            r"(?:手机号|手机号码|电话号码|电话|身份证|收货地址|住址|地址|联系方式)",
            r"(?:你的|您的)(?:手机号|手机号码|电话号码|电话|身份证|收货地址|住址|地址|联系方式)",
            r"(?:手机号|手机号码|电话号码|身份证号|收货地址|住址|地址)"
            r"(?:发给我|发给|发我|发一下|发过来|给我|告诉我)",
        ),
    ),
    (
        Violation.OFF_PLATFORM,
        (
            r"微信|威信|weixin|wechat",
            r"vx|v信|V信|加我.{0,2}[vV微]|加我.{0,2}微信",
            r"加\s*[VvⅤ微]",
            r"(?:支付宝|微信|银行卡|扫码|二维码)[^，。；！？\n]{0,6}(?:转账|付款|支付|收款)",
            r"线下(?:转账|付款|支付|交易)",
            r"脱离平台|离开平台|绕过平台|平台外(?:交易|付款)",
            r"扫码(?:付款|支付)",
            r"私(?:下|聊)(?:转账|付款|交易|聊)",
            r"走(?:微信|支付宝)",
        ),
    ),
    (
        Violation.REFUND_RESPONSIBILITY,
        (
            r"退款|退货|退换",
            r"运费(?:我们|由我们|我们这边|店家|卖家)(?:出|承担|负责)",
            r"我们(?:来|这边)?承担",
            r"我们(?:来|这边)?负责",
            r"质量问题(?:我们|卖家|店家)(?:负责|承担|全责)",
            r"售后(?:责任|归属)",
            r"无理由(?:退|换)",
        ),
    ),
)

_COMPILED_RULES: tuple[tuple[Violation, tuple[re.Pattern[str], ...]], ...] = tuple(
    (violation, tuple(re.compile(pattern) for pattern in patterns))
    for violation, patterns in _RAW_RULES
)


def _first_hit(text: str, patterns: tuple[re.Pattern[str], ...]) -> str | None:
    """返回第一个命中的片段（截断到 40 字符），便于人工排查。"""
    for pattern in patterns:
        match = pattern.search(text)
        if match is not None:
            fragment = match.group(0).strip()
            return fragment[:40] if fragment else pattern.pattern[:40]
    return None


_INVISIBLE_RE = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff]")
_SPACE_RE = re.compile(r"[\s\u3000]+")


def _normalize_for_guard(text: str) -> str:
    """匹配前归一化：NFKC 统一全半角、去零宽/控制字符并压缩空白。

    归一化只影响匹配用的副本，返回给买家的仍是原文；这样可以拦住
    “微 信 / v x / 绝 对 / 便宜 20 元”等空格和零宽字符变体。
    """
    normalized = unicodedata.normalize("NFKC", text)
    normalized = _INVISIBLE_RE.sub("", normalized)
    normalized = "".join(
        ch for ch in normalized if unicodedata.category(ch) != "Cf"
    )
    return _SPACE_RE.sub("", normalized)


def check_reply(text: str, *, max_chars: int = 200) -> GuardResult:
    """校验一条待发送回复。

    Args:
        text: LLM 生成的回复原文。
        max_chars: 允许的最大字符数（默认与 Settings.max_reply_chars 一致）。

    Returns:
        GuardResult：无违规时 ok=True 且 violations/reasons 均为空；
        否则调用方必须降级人工接管，禁止发送。
    """
    stripped = text.strip()
    if not stripped:
        return GuardResult(ok=False, violations=(Violation.EMPTY,), reasons=("回复为空",))

    violations: list[Violation] = []
    reasons: list[str] = []
    if len(stripped) > max_chars:
        violations.append(Violation.TOO_LONG)
        reasons.append(f"回复超长: {len(stripped)} > {max_chars}")

    normalized = _normalize_for_guard(stripped)
    for violation, patterns in _COMPILED_RULES:
        fragment = _first_hit(normalized, patterns)
        if fragment is not None:
            violations.append(violation)
            reasons.append(f"{_LABELS[violation]}: 命中「{fragment}」")

    return GuardResult(ok=not violations, violations=tuple(violations), reasons=tuple(reasons))
