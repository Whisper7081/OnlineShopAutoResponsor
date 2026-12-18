"""议价频率识别：同一买家滑动窗口内反复议价，超过阈值即低频告警。

只识别文本并维护每买家的时间戳队列；不写审计、不发通知。
"""

from __future__ import annotations

import re
from collections import deque
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta

#: 议价关键词（命中任一即计一次议价）。
BARGAIN_PATTERN = re.compile(
    r"便宜|优惠|打折|降价|砍价|讲价|讲个价|最低(?:价|多少|能)|"
    r"还能少|再少|能少|少点|少一点|抹零|让点价|让利|包邮"
)


def is_bargain(text: str) -> bool:
    """判断一条买家消息是否包含议价诉求。"""
    return bool(text and BARGAIN_PATTERN.search(text))


@dataclass(frozen=True, slots=True)
class BargainObservation:
    """一次观察结果：窗口内议价次数与是否达到告警阈值。"""

    count: int
    alert: bool


class BargainingTracker:
    """按买家维护滑动窗口内的议价时间戳。

    单进程内存态；重启后可由 `MonitorService` 从本地互动流水回填最近窗口内
    的买家消息（见 `hydrate`），避免进程重启把刚发生的议价次数清零。
    """

    def __init__(
        self,
        *,
        window_hours: float = 24.0,
        limit: int = 3,
    ) -> None:
        if window_hours <= 0:
            raise ValueError("window_hours 必须大于 0")
        if limit < 0:
            raise ValueError("limit 不能为负数")
        self._window = timedelta(hours=window_hours)
        self._limit = limit
        self._entries: dict[str, deque[datetime]] = {}
        self._hydrated: set[str] = set()

    @property
    def window(self) -> timedelta:
        return self._window

    @property
    def limit(self) -> int:
        return self._limit

    def observe(
        self, buyer_id: str, text: str, *, now: datetime | None = None
    ) -> BargainObservation:
        """记录一次观察（若消息是议价则计数），返回窗口内计数与是否超阈值。"""
        moment = now or datetime.now()
        queue = self._entries.setdefault(buyer_id, deque())
        self._prune(queue, moment)
        if is_bargain(text):
            queue.append(moment)
        return BargainObservation(count=len(queue), alert=len(queue) > self._limit)

    def hydrate(
        self,
        buyer_id: str,
        messages: Iterable[tuple[datetime, str]],
        *,
        now: datetime | None = None,
    ) -> None:
        """用本地历史消息回填窗口；调用后该买家在窗口内已有议价会被计入。"""
        moment = now or datetime.now()
        queue: deque[datetime] = deque()
        for stamp, text in messages:
            if not is_bargain(text):
                continue
            if stamp < moment - self._window or stamp > moment:
                continue
            queue.append(stamp)
        ordered = sorted(queue)
        self._entries[buyer_id] = deque(ordered)
        self._hydrated.add(buyer_id)

    def is_hydrated(self, buyer_id: str) -> bool:
        return buyer_id in self._hydrated

    def count(self, buyer_id: str, *, now: datetime | None = None) -> int:
        """当前窗口内该买家的议价次数（只读查询，不改状态）。"""
        moment = now or datetime.now()
        queue = self._entries.get(buyer_id)
        if queue is None:
            return 0
        self._prune(queue, moment)
        return len(queue)

    def _prune(self, queue: deque[datetime], now: datetime) -> None:
        cutoff = now - self._window
        while queue and queue[0] < cutoff:
            queue.popleft()
