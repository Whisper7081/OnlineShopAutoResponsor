"""异常行为识别规则（只识别、只告警，不自动处置）。

纯函数：输入买家消息文本，输出命中的高风险信号；不写审计、不发通知。
落审计与 QQ 群告警由 `monitor.service.MonitorService` 负责。

覆盖四类经营侧风险信号（见 docs/development-plan.md §4）：
- 退款不退货：退款/退钱且明确不退货、不寄回；
- 虚假物流：虚假发货、空包、物流不动、签收未收到；
- 辱骂骚扰：直接辱骂、威胁、人身攻击；
- 诱导脱离平台交易：加微信/QQ/支付宝转账、扫码、线下交易等。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum

#: 单条告警里最多保留的命中片段数量（避免长文本把通知撑爆）。
MAX_MATCHED_SIGNALS = 6


class AnomalyKind(StrEnum):
    REFUND_NO_RETURN = "refund_no_return"
    FAKE_LOGISTICS = "fake_logistics"
    ABUSIVE = "abusive"
    OFF_PLATFORM = "off_platform"


LABELS: dict[AnomalyKind, str] = {
    AnomalyKind.REFUND_NO_RETURN: "疑似退款不退货",
    AnomalyKind.FAKE_LOGISTICS: "疑似虚假物流",
    AnomalyKind.ABUSIVE: "疑似辱骂骚扰",
    AnomalyKind.OFF_PLATFORM: "疑似诱导脱离平台交易",
}


@dataclass(frozen=True, slots=True)
class AnomalyHit:
    """一次命中：kind 标识风险类别，matched 保留命中的原文片段供人工核对。"""

    kind: AnomalyKind
    label: str
    matched: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class _Rule:
    kind: AnomalyKind
    patterns: tuple[re.Pattern[str], ...]


# 退款不退货：必须同时出现「退款/退钱」和「不退货/不寄回」语义，避免把普通退款咨询误报。
_REFUND_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?:仅|只)退款"),
    re.compile(r"退款(?:但)?不退货"),
    re.compile(r"退(?:钱|款).{0,8}不(?:退货|退回|寄回|退)"),
    re.compile(r"(?:不退货|不寄回|不退回).{0,8}(?:退款|退钱)"),
)

# 虚假物流：虚假发货/空包/刷单，或物流/签收状态与买家说法矛盾。
_LOGISTICS_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"虚假发货|(?:假|空)包(?:裹|发货)?|刷单"),
    re.compile(
        r"(?:物流|快递).{0,8}(?:不动|没动|不更新|没有更新|查不到|没信息|无信息|失踪|是假的)"
    ),
    re.compile(r"运单号.{0,8}(?:假的|假的吧|不动|查不到|不存在)"),
    re.compile(r"(?:显示|已)签收.{0,10}(?:没收到|未收到|没拿到|没见到|没收到货)"),
    re.compile(r"(?:没收到|未收到)(?:货|货呢|东西)?.{0,10}(?:显示|已).{0,2}签收"),
)

# 辱骂骚扰：中文直接辱骂词 + 英文缩写；不做情感分析，命中即告警等人工确认。
_ABUSIVE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"傻[逼比屄bB]|煞笔|脑残|智障|弱智|去死|死全家|滚开|滚蛋|滚远点|滚出去|"
        r"废物|神经病|王八蛋|狗东西|畜生|混蛋|贱人|傻叉|蠢货|蠢猪|白痴"
    ),
    re.compile(r"你(?:是|真|就是|个)?(?:傻|蠢|有病|神经)"),
    re.compile(r"妈的|他妈|操你|草泥马|去你妈|nmsl", re.IGNORECASE),
    re.compile(r"垃圾(?:东西|货|卖家|客服|店|人)"),
    re.compile(r"有病吧|有病吧你|一群有病"),
    re.compile(r"(?i)(?<![a-z])sb(?![a-z])"),
)

# 诱导脱离平台交易：平台外联系方式/支付方式 + 引导动作，或明确的站外交易表述。
_OFF_PLATFORM_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"(?:加|发|留|给|扫|走|转|用|换)(?:我|我个|个|一下)?(?:微信|vx|v信|wx|weixin|"
        r"qq|扣扣|支付宝|zfb|二维码|收款码|银行卡)",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?:微信|vx|v信|wx|weixin|qq|扣扣|支付宝|zfb|二维码|收款码|银行卡).{0,8}"
        r"(?:聊|转账|付款|支付|联系|加我|扫我|交易)",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?:微信|vx|v信|wx|qq|扣扣|支付宝|zfb|二维码|银行卡|手机号|电话).{0,6}"
        r"(?:多少|发我|发一下|给我|联系|转账|付款)",
        re.IGNORECASE,
    ),
    re.compile(r"脱离平台|平台外|平台以外|私下交易|线下交易|不走平台|绕过平台|站外交易"),
    re.compile(r"(?:加|给|留|发)(?:我|我个|个|一下)?(?:联系方式|电话|手机号)"),
    re.compile(r"打我电话|电话联系|手机联系|加我好友|加个好友"),
    re.compile(r"扫码付款|扫我二维码|扫二维码付款"),
    re.compile(r"(?i)(?:加|发|留|给|走|转|用|换)(?:我|我个|个|一下)?v(?![a-z])"),
)

_RULES: tuple[_Rule, ...] = (
    _Rule(AnomalyKind.REFUND_NO_RETURN, _REFUND_PATTERNS),
    _Rule(AnomalyKind.FAKE_LOGISTICS, _LOGISTICS_PATTERNS),
    _Rule(AnomalyKind.ABUSIVE, _ABUSIVE_PATTERNS),
    _Rule(AnomalyKind.OFF_PLATFORM, _OFF_PLATFORM_PATTERNS),
)


def detect_anomalies(text: str) -> tuple[AnomalyHit, ...]:
    """识别文本中的高风险信号；每个类别最多返回一条命中，按固定顺序输出。"""
    if not text or not text.strip():
        return ()
    hits: list[AnomalyHit] = []
    for rule in _RULES:
        matched: list[str] = []
        for pattern in rule.patterns:
            for match in pattern.finditer(text):
                fragment = " ".join(match.group(0).split())
                if fragment and fragment not in matched:
                    matched.append(fragment)
                if len(matched) >= MAX_MATCHED_SIGNALS:
                    break
            if len(matched) >= MAX_MATCHED_SIGNALS:
                break
        if matched:
            hits.append(
                AnomalyHit(
                    kind=rule.kind,
                    label=LABELS[rule.kind],
                    matched=tuple(matched[:MAX_MATCHED_SIGNALS]),
                )
            )
    return tuple(hits)
