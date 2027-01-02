"""买家上下文抽象（群答疑只读用）。

设计边界：
- 上下文**只读**：来自会话状态机/会话存储，群答疑不得写回；
- 只包含给内部运营看的信息（状态、最近消息、最近真人回复、商品标题），
  敏感信息（手机号/邮箱/长数字）在实现层脱敏；
- `service/qq/` 只依赖这里的协议，不直接碰会话存储（AGENTS.md §6 依赖方向）。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True, slots=True)
class BuyerContext:
    """某个买家会话的只读快照。"""

    buyer_id: str
    state: str
    pause_reason: str | None = None
    recent_messages: tuple[tuple[str, str], ...] = ()  # (role, text)，时间正序
    last_human_reply: str | None = None
    item_id: str | None = None
    item_title: str | None = None
    profile_memory: str = ""

    def is_empty(self) -> bool:
        return (
            not self.profile_memory and not self.recent_messages and self.last_human_reply is None
        )


class BuyerContextProvider(Protocol):
    """按 buyer_id 读取上下文；拿不到返回 None（调用方不得编造）。"""

    async def load(self, buyer_id: str) -> BuyerContext | None: ...
