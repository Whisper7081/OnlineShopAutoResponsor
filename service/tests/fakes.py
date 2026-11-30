"""测试替身：可编排的 LLM 客户端。"""

from __future__ import annotations

from collections.abc import Sequence

from agent.llm import ChatTurn, LLMError


class FakeLLM:
    """按顺序返回预设结果；元素是异常实例时抛出。"""

    def __init__(self, replies: Sequence[str | Exception]) -> None:
        self.replies: list[str | Exception] = list(replies)
        self.calls: list[tuple[str, list[ChatTurn]]] = []

    async def complete(self, *, system: str, turns: Sequence[ChatTurn]) -> str:
        self.calls.append((system, list(turns)))
        if not self.replies:
            raise LLMError("FakeLLM 没有更多预设回复")
        item = self.replies.pop(0)
        if isinstance(item, Exception):
            raise item
        return item
