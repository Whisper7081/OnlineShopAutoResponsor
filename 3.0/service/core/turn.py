"""单次自动处理的控制版本；工具只依赖 core，不反向依赖管线。"""

from contextvars import ContextVar
from dataclasses import dataclass


@dataclass(frozen=True)
class AutomaticTurn:
    buyer_id: str
    event_id: str
    version: int


current_turn: ContextVar[AutomaticTurn | None] = ContextVar("automatic_turn", default=None)
