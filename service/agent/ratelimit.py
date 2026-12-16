"""自动回复频率上限：滑动窗口限制每分钟真正发出的自动回复条数。

只统计真正发出的自动回复（LLM 生成 / 定制固定话术）；护栏降级话术不占用额度，
避免「降级为人工接管」时反而被限流挡住。`limit <= 0` 表示不限制。

超过上限时不发送新回复，只记录入站消息并写审计 `reply.skipped`
（result=rate_limited）；会话状态保持 auto，窗口滚动后自动恢复回复。
"""

from __future__ import annotations

import time
from collections import deque
from collections.abc import Callable


class SlidingWindowLimiter:
    """按时间窗口计数的限流器；时间由注入的 `clock` 提供，便于单测。"""

    def __init__(
        self,
        limit: int,
        *,
        window_seconds: float = 60.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if window_seconds <= 0:
            raise ValueError("window_seconds 必须大于 0")
        self._limit = max(limit, 0)
        self._window = window_seconds
        self._clock = clock
        self._stamps: deque[float] = deque()

    @property
    def limit(self) -> int:
        return self._limit

    def try_acquire(self) -> bool:
        """尝试占用一次额度；超过上限返回 False（不记录时间）。"""
        if self._limit <= 0:
            return True
        if self.is_limited():
            return False
        self._stamps.append(self._clock())
        return True

    def is_limited(self) -> bool:
        """只读判断当前窗口是否已达上限（不记录时间，不改变窗口）。"""
        if self._limit <= 0:
            return False
        cutoff = self._clock() - self._window
        while self._stamps and self._stamps[0] <= cutoff:
            self._stamps.popleft()
        return len(self._stamps) >= self._limit

    def reset(self) -> None:
        self._stamps.clear()
