"""发送侧风控：频率上限、会话冷却、内容去重、静默时段与失败熔断。

微信《个人账号使用规范》禁止第三方自动化操作，检测维度里最容易命中的是
「操作异常」：短时间高频消息、批量重复内容、异常时段活动。本模块不做协议
伪装，只把自动化行为压到接近人工客服的节奏，并在连续失败时主动停手。
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from wechat.targets import WechatTarget

_DAY_SECONDS = 86_400.0


@dataclass(frozen=True, slots=True)
class GuardPolicy:
    """保守默认值：宁可比人工慢，也不要踩频率风控。"""

    min_interval_seconds: float = 30.0
    max_per_minute: int = 3
    max_per_day: int = 100
    dedupe_seconds: float = 600.0
    quiet_hours: str = "23:00-08:00"
    breaker_failures: int = 3
    breaker_cooldown_seconds: float = 900.0


def parse_quiet_hours(raw: str) -> tuple[int, int] | None:
    """解析 `23:00-08:00`；空串表示关闭，非法格式抛 ValueError。"""
    text = raw.strip()
    if not text:
        return None
    start_raw, separator, end_raw = text.partition("-")
    if not separator:
        raise ValueError("静默时段格式应为 HH:MM-HH:MM")
    try:
        start = _minutes(start_raw)
        end = _minutes(end_raw)
    except ValueError as exc:
        raise ValueError("静默时段格式应为 HH:MM-HH:MM") from exc
    if start == end:
        return None
    return start, end


def _minutes(value: str) -> int:
    hour_raw, separator, minute_raw = value.strip().partition(":")
    if not separator:
        raise ValueError("缺少分钟")
    hour, minute = int(hour_raw), int(minute_raw)
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError("时间越界")
    return hour * 60 + minute


class SendGuard:
    def __init__(
        self,
        policy: GuardPolicy | None = None,
        *,
        clock: Callable[[], float] = time.monotonic,
        wall_clock: Callable[[], datetime] = datetime.now,
    ) -> None:
        self._policy = policy or GuardPolicy()
        self._clock = clock
        self._wall_clock = wall_clock
        self._quiet = parse_quiet_hours(self._policy.quiet_hours)
        self._sent: list[float] = []
        self._last_by_target: dict[WechatTarget, float] = {}
        self._last_by_text: dict[tuple[str, str], float] = {}
        self._failures = 0
        self._breaker_until = 0.0

    @property
    def policy(self) -> GuardPolicy:
        return self._policy

    def check(self, target: WechatTarget, text: str, *, urgent: bool = False) -> str | None:
        """返回拒绝原因；None 表示放行。放行后调用方须调用 record_*。

        urgent=True 用于捞人/告警：跳过静默时段、会话冷却与去重，只保留
        每分钟/每天上限和失败熔断，避免告警被拟人节奏拖住。
        """
        now = self._clock()
        if not urgent and self._in_quiet_hours():
            return "quiet_hours"
        if now < self._breaker_until:
            return "send_circuit_open"
        if not urgent:
            last_target = self._last_by_target.get(target)
            if last_target is not None and now - last_target < self._policy.min_interval_seconds:
                return "target_cooldown"
        self._prune(now)
        if self._count_since(now, 60.0) >= self._policy.max_per_minute:
            return "rate_limited"
        if len(self._sent) >= self._policy.max_per_day:
            return "daily_limit"
        if not urgent:
            last_text = self._last_by_text.get((target.target, text))
            if last_text is not None and now - last_text < self._policy.dedupe_seconds:
                return "duplicate_text"
        return None

    def record_success(self, target: WechatTarget, text: str) -> None:
        now = self._clock()
        self._sent.append(now)
        self._last_by_target[target] = now
        self._last_by_text[(target.target, text)] = now
        self._failures = 0

    def record_failure(self) -> None:
        self._failures += 1
        if self._failures >= self._policy.breaker_failures:
            self._breaker_until = self._clock() + self._policy.breaker_cooldown_seconds
            self._failures = 0

    def _prune(self, now: float) -> None:
        cutoff = now - _DAY_SECONDS
        if self._sent and self._sent[0] < cutoff:
            self._sent = [ts for ts in self._sent if ts >= cutoff]

    def _count_since(self, now: float, window: float) -> int:
        cutoff = now - window
        return sum(1 for ts in self._sent if ts >= cutoff)

    def _in_quiet_hours(self) -> bool:
        if self._quiet is None:
            return False
        start, end = self._quiet
        current = self._wall_clock()
        minute = current.hour * 60 + current.minute
        if start < end:
            return start <= minute < end
        return minute >= start or minute < end
