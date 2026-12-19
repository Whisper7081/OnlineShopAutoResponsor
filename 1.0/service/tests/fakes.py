"""测试替身：可编排的 LLM 客户端、QQ 发送客户端、通知器。"""

from __future__ import annotations

from collections.abc import Sequence

from agent.llm import ChatTurn, LLMError
from core.notify import AlertNotice, CustomizationNotice, EscalationNotice
from qq.models import SendOutcome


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


class RecordingQQBotClient:
    """记录所有群消息；可配置为失败或直接抛异常，用于验证降级路径。"""

    def __init__(
        self,
        *,
        fail: bool = False,
        raise_exc: Exception | None = None,
        error: str = "mock send failure",
    ) -> None:
        self.sent: list[tuple[str, str]] = []
        self.reply_to_ids: list[str | None] = []
        self.sent_images: list[str] = []
        self.fail = fail
        self.raise_exc = raise_exc
        self.error = error
        self.closed = False

    @property
    def sent_texts(self) -> list[str]:
        return [text for _, text in self.sent]

    async def send_group_message(
        self,
        text: str,
        *,
        group_openid: str | None = None,
        reply_to_msg_id: str | None = None,
        msg_seq: int = 1,
    ) -> SendOutcome:
        if self.raise_exc is not None:
            raise self.raise_exc
        self.sent.append((group_openid or "", text))
        self.reply_to_ids.append(reply_to_msg_id)
        if self.fail:
            return SendOutcome(ok=False, attempts=3, error=self.error)
        return SendOutcome(ok=True, message_id=f"qq-msg-{len(self.sent)}", attempts=1)

    async def send_group_image(
        self,
        image_url: str,
        *,
        group_openid: str | None = None,
        reply_to_msg_id: str | None = None,
        msg_seq: int = 1,
    ) -> SendOutcome:
        if self.raise_exc is not None:
            raise self.raise_exc
        if self.fail:
            return SendOutcome(ok=False, attempts=3, error=self.error)
        self.sent_images.append(image_url)
        return SendOutcome(ok=True, message_id=f"qq-img-{len(self.sent_images)}", attempts=1)

    async def aclose(self) -> None:
        self.closed = True


class RecordingNotifier:
    """记录三类通知；`raise_exc` 用于验证「通知故障不得打断主链路」。"""

    def __init__(
        self, *, fail: bool = False, raise_exc: Exception | None = None
    ) -> None:
        self.customizations: list[CustomizationNotice] = []
        self.escalations: list[EscalationNotice] = []
        self.alerts: list[AlertNotice] = []
        self.fail = fail
        self.raise_exc = raise_exc

    def _check(self) -> bool:
        if self.raise_exc is not None:
            raise self.raise_exc
        return not self.fail

    async def send_customization(self, notice: CustomizationNotice) -> bool:
        ok = self._check()
        self.customizations.append(notice)
        return ok

    async def send_escalation(self, notice: EscalationNotice) -> bool:
        ok = self._check()
        self.escalations.append(notice)
        return ok

    async def send_alert(self, notice: AlertNotice) -> bool:
        ok = self._check()
        self.alerts.append(notice)
        return ok