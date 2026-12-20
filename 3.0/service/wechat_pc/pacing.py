"""拟人化节奏：把自动化发送的时序压到接近人工客服。

注意：这是**行为层**的相似度，不是客户端伪装。不改客户端、不注入、不伪造
设备指纹；登录环境和账号历史仍然是风控的主要变量。
"""

from __future__ import annotations

import random
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True, slots=True)
class PacingPolicy:
    enabled: bool = True
    # 看到消息后先停一下再开始“打字”（真人平均 5–30s 才动手）
    base_delay_seconds: float = 8.0
    # 0.5s/字 ≈ 120 字/分钟，普通熟练用户的上限，不是速录级
    per_char_seconds: float = 0.5
    max_delay_seconds: float = 90.0
    jitter_ratio: float = 0.3
    # 偶尔“打一半去忙别的”：按概率插入一次长停顿
    long_pause_probability: float = 0.15
    long_pause_seconds: float = 45.0
    active_hours: str = "09:00-12:00,13:30-18:00,19:30-22:00"
    skip_probability: float = 0.0


def parse_active_hours(raw: str) -> list[tuple[int, int]]:
    """解析 `09:00-12:00,13:30-18:00`；空串表示全天。"""
    text = raw.strip()
    if not text:
        return []
    windows: list[tuple[int, int]] = []
    for piece in text.split(","):
        item = piece.strip()
        if not item:
            continue
        start_raw, separator, end_raw = item.partition("-")
        if not separator:
            raise ValueError("活跃时段格式应为 HH:MM-HH:MM，多个时段用逗号分隔")
        windows.append((_minutes(start_raw), _minutes(end_raw)))
    return windows


def _minutes(value: str) -> int:
    hour_raw, separator, minute_raw = value.strip().partition(":")
    if not separator:
        raise ValueError("缺少分钟")
    hour, minute = int(hour_raw), int(minute_raw)
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError("时间越界")
    return hour * 60 + minute


class HumanPacer:
    def __init__(
        self,
        policy: PacingPolicy | None = None,
        *,
        rng: random.Random | None = None,
        wall_clock: Callable[[], datetime] = datetime.now,
    ) -> None:
        self._policy = policy or PacingPolicy()
        self._rng = rng or random.Random()
        self._wall_clock = wall_clock
        self._windows = parse_active_hours(self._policy.active_hours)

    @property
    def policy(self) -> PacingPolicy:
        return self._policy

    def in_active_hours(self) -> bool:
        if not self._policy.enabled or not self._windows:
            return True
        minute = self._wall_clock().hour * 60 + self._wall_clock().minute
        for start, end in self._windows:
            if start <= end:
                if start <= minute < end:
                    return True
            elif minute >= start or minute < end:
                return True
        return False

    def should_skip(self) -> bool:
        if not self._policy.enabled:
            return False
        probability = min(max(self._policy.skip_probability, 0.0), 1.0)
        return probability > 0 and self._rng.random() < probability

    def delay_for(self, text: str) -> float:
        if not self._policy.enabled:
            return 0.0
        base = self._policy.base_delay_seconds + len(text) * self._policy.per_char_seconds
        if self._policy.long_pause_probability > 0 and (
            self._rng.random() < self._policy.long_pause_probability
        ):
            base += self._policy.long_pause_seconds
        jitter = base * self._rng.uniform(-self._policy.jitter_ratio, self._policy.jitter_ratio)
        seconds = base + jitter
        return max(0.0, min(seconds, self._policy.max_delay_seconds))
