"""高频问题聚合与规则/商品详情缺口分析（只读）。

来源：`service/learning/` 的本地互动流水（`journal/YYYY-MM-DD.jsonl`），只统计
`role=buyer` 的消息，不读外部平台接口。输出按买家问题原文聚类后的高频列表，
并按主题检查 `agent/reply-rules.md` 与（可选的）商品详情是否覆盖。
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Protocol

#: 单次查询允许的最大回看天数 / 返回问题数。
MAX_DAYS = 30
MAX_LIMIT = 100
DEFAULT_DAYS = 7
DEFAULT_LIMIT = 20

_QUESTION_MARK = re.compile(r"[?？]")
_QUESTION_TAIL = re.compile(r"(?:吗|呢|么)[\s。.!！~～]*$")
_QUESTION_WORDS = re.compile(
    r"怎么|如何|多久|几天|多少|什么|哪个|哪些|在哪|哪里|能不能|可不可以|可以吗|"
    r"是否|有没有|请问|多长|多大|多厚|多宽|多重|几成新|多少钱|啥时候|什么时候"
)
_PUNCTUATION = re.compile(r"[\s\u3000，。！？、；：,.!?;:~～…\"'“”‘’（）()【】\[\]{}<>《》]+")


class JournalReader(Protocol):
    """最小只读协议：`LearningStore` 天然满足。"""

    def read_journal(self, day: str) -> list[dict[str, object]]: ...


def is_question(text: str) -> bool:
    """判断一条买家消息是否像提问。"""
    raw = (text or "").strip()
    if not raw:
        return False
    if _QUESTION_MARK.search(raw):
        return True
    if _QUESTION_TAIL.search(raw):
        return True
    return bool(_QUESTION_WORDS.search(raw))


def normalize_question(text: str) -> str:
    """问题聚类键：去标点、去空白、英文小写。"""
    return _PUNCTUATION.sub("", text.strip().lower())


@dataclass(frozen=True, slots=True)
class TopicSpec:
    """一个问题主题：question_keywords 用于归类，coverage_keywords 用于判断是否被覆盖。"""

    name: str
    question_keywords: tuple[str, ...]
    coverage_keywords: tuple[str, ...]


#: 主题表；`其他` 只承接收不到主题的问题，不参与缺口判定。
TOPICS: tuple[TopicSpec, ...] = (
    TopicSpec(
        "商品属性",
        (
            "材质",
            "皮质",
            "皮料",
            "尺寸",
            "大小",
            "多大",
            "多长",
            "多宽",
            "多厚",
            "颜色",
            "重量",
            "克重",
            "成色",
            "几成新",
            "品牌",
            "型号",
            "规格",
        ),
        ("材质", "尺寸", "颜色", "成色", "重量", "规格", "属性"),
    ),
    TopicSpec(
        "发货物流",
        ("发货", "多久发", "几天发", "什么时候发", "快递", "物流", "运费", "邮费", "包邮"),
        ("发货", "物流", "快递", "运费", "邮费", "包邮"),
    ),
    TopicSpec(
        "价格优惠",
        ("多少钱", "价格", "便宜", "优惠", "打折", "议价", "砍价", "最低", "少点", "包邮"),
        ("价格", "优惠", "议价", "不承诺价格"),
    ),
    TopicSpec(
        "定制",
        ("定制", "刻字", "刻名", "改尺寸", "图案", "印字"),
        ("定制", "刻字"),
    ),
    TopicSpec(
        "售后",
        ("退换", "退货", "退款", "售后", "保修", "质保", "坏了", "维修", "换货"),
        ("售后", "退换", "退款", "保修", "质保"),
    ),
    TopicSpec(
        "使用功能",
        ("怎么用", "如何使用", "功能", "能用", "适合", "装得下", "容量", "用途"),
        ("功能", "用途", "使用", "容量"),
    ),
    TopicSpec(
        "地址收货",
        ("地址", "改地址", "填错", "收货", "电话", "手机号"),
        ("地址", "收货"),
    ),
    TopicSpec("发票", ("发票", "开票"), ("发票",)),
)


@dataclass(frozen=True, slots=True)
class QuestionItem:
    question: str
    count: int
    buyer_count: int
    last_seen: str
    topics: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class TopicStat:
    topic: str
    question_count: int
    rules_covered: bool
    item_covered: bool | None = None
    gap: bool = False


@dataclass(frozen=True, slots=True)
class QuestionReport:
    days: int
    scanned_messages: int
    question_messages: int
    questions: tuple[QuestionItem, ...]
    topics: tuple[TopicStat, ...]
    gaps: tuple[TopicStat, ...]
    generated_at: str


@dataclass(slots=True)
class _Cluster:
    question: str
    count: int = 0
    buyers: set[str] = field(default_factory=set)
    last_seen: str = ""
    topics: set[str] = field(default_factory=set)


def _topics_for(text: str) -> tuple[str, ...]:
    normalized = normalize_question(text)
    matched = [
        spec.name for spec in TOPICS if any(word in normalized for word in spec.question_keywords)
    ]
    return tuple(matched) if matched else ("其他",)


def _covered(text: str, keywords: tuple[str, ...]) -> bool:
    if not keywords:
        return True
    return any(word in text for word in keywords)


def _parse_ts(raw: object) -> str:
    return raw.strip() if isinstance(raw, str) else ""


def build_question_report(
    reader: JournalReader,
    *,
    days: int = DEFAULT_DAYS,
    limit: int = DEFAULT_LIMIT,
    rules_text: str = "",
    item_text: str | None = None,
    now: datetime | None = None,
) -> QuestionReport:
    """从本地互动流水聚合最近 `days` 天的买家提问，并标注规则/商品覆盖缺口。"""
    moment = now or datetime.now()
    days = max(1, min(days, MAX_DAYS))
    limit = max(1, min(limit, MAX_LIMIT))

    clusters: dict[str, _Cluster] = {}
    scanned = 0
    question_messages = 0
    for offset in range(days):
        day = (moment.date() - timedelta(days=offset)).isoformat()
        for entry in reader.read_journal(day):
            if entry.get("role") != "buyer":
                continue
            text = entry.get("text")
            if not isinstance(text, str) or not text.strip():
                continue
            scanned += 1
            if not is_question(text):
                continue
            question_messages += 1
            key = normalize_question(text)
            if not key:
                continue
            cluster = clusters.get(key)
            if cluster is None:
                cluster = _Cluster(question=key, topics=set(_topics_for(text)))
                clusters[key] = cluster
            cluster.count += 1
            buyer_id = entry.get("buyer_id")
            if isinstance(buyer_id, str) and buyer_id:
                cluster.buyers.add(buyer_id)
            stamp = _parse_ts(entry.get("ts"))
            if stamp > cluster.last_seen:
                cluster.last_seen = stamp

    # 先按出现时间倒序，再按次数稳定倒序：次数降序、同次数更近的排前面
    ordered = list(clusters.values())
    ordered.sort(key=lambda item: item.last_seen, reverse=True)
    ordered.sort(key=lambda item: item.count, reverse=True)

    questions = tuple(
        QuestionItem(
            question=item.question,
            count=item.count,
            buyer_count=len(item.buyers),
            last_seen=item.last_seen,
            topics=tuple(sorted(item.topics)),
        )
        for item in ordered[:limit]
    )

    topic_counts: dict[str, int] = defaultdict(int)
    for item in clusters.values():
        for topic in item.topics:
            topic_counts[topic] += item.count

    specs = {spec.name: spec for spec in TOPICS}
    topic_stats: list[TopicStat] = []
    for topic, count in sorted(topic_counts.items(), key=lambda pair: (-pair[1], pair[0])):
        spec = specs.get(topic)
        if spec is None:
            # `其他`：无法判断主题，不当作规则缺口
            topic_stats.append(
                TopicStat(
                    topic=topic,
                    question_count=count,
                    rules_covered=True,
                    item_covered=True if item_text is not None else None,
                    gap=False,
                )
            )
            continue
        rules_covered = _covered(rules_text, spec.coverage_keywords)
        item_covered = (
            _covered(item_text, spec.coverage_keywords) if item_text is not None else None
        )
        gap = not rules_covered or item_covered is False
        topic_stats.append(
            TopicStat(
                topic=topic,
                question_count=count,
                rules_covered=rules_covered,
                item_covered=item_covered,
                gap=gap,
            )
        )

    gaps = tuple(stat for stat in topic_stats if stat.gap)
    return QuestionReport(
        days=days,
        scanned_messages=scanned,
        question_messages=question_messages,
        questions=questions,
        topics=tuple(topic_stats),
        gaps=gaps,
        generated_at=moment.isoformat(timespec="seconds"),
    )
