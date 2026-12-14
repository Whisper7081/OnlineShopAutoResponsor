"""经营侧监控模块（P2）：异常行为识别、议价频率告警、高频问题聚合。

监控只做识别与告警，不自动处置买家会话，也不影响自动回复主链路。
"""

from __future__ import annotations

from monitor.anomalies import LABELS, AnomalyHit, AnomalyKind, detect_anomalies
from monitor.bargaining import BARGAIN_PATTERN, BargainingTracker, BargainObservation, is_bargain
from monitor.questions import (
    QuestionItem,
    QuestionReport,
    TopicSpec,
    TopicStat,
    build_question_report,
    is_question,
    normalize_question,
)
from monitor.service import MonitorService

__all__ = [
    "BARGAIN_PATTERN",
    "LABELS",
    "AnomalyHit",
    "AnomalyKind",
    "BargainObservation",
    "BargainingTracker",
    "MonitorService",
    "QuestionItem",
    "QuestionReport",
    "TopicSpec",
    "TopicStat",
    "build_question_report",
    "detect_anomalies",
    "is_bargain",
    "is_question",
    "normalize_question",
]
