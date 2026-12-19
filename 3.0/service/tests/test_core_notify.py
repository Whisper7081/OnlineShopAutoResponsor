from __future__ import annotations

import pytest

from core.notify import AlertNotice, CompositeNotifier, CustomizationNotice, EscalationNotice


class RecordingNotifier:
    def __init__(self, *, result: bool = True, error: Exception | None = None) -> None:
        self.result = result
        self.error = error
        self.calls: list[tuple[str, object]] = []

    async def send_customization(self, notice: CustomizationNotice) -> bool:
        self.calls.append(("customization", notice))
        if self.error is not None:
            raise self.error
        return self.result

    async def send_escalation(self, notice: EscalationNotice) -> bool:
        self.calls.append(("escalation", notice))
        if self.error is not None:
            raise self.error
        return self.result

    async def send_alert(self, notice: AlertNotice) -> bool:
        self.calls.append(("alert", notice))
        if self.error is not None:
            raise self.error
        return self.result


@pytest.mark.asyncio
async def test_composite_notifier_empty_returns_false() -> None:
    notifier = CompositeNotifier(())

    assert await notifier.send_customization(CustomizationNotice("b1", "买家", "定制")) is False
    assert await notifier.send_escalation(EscalationNotice("b1", "买家", "原因")) is False
    assert await notifier.send_alert(AlertNotice("kind", "标题", "详情")) is False


@pytest.mark.asyncio
async def test_composite_notifier_calls_all_channels_and_succeeds() -> None:
    first = RecordingNotifier(result=True)
    second = RecordingNotifier(result=True)
    notifier = CompositeNotifier((first, second))

    custom = CustomizationNotice("b1", "买家", "定制")
    escalation = EscalationNotice("b1", "买家", "需人工")
    alert = AlertNotice("test", "标题", "详情")

    assert await notifier.send_customization(custom) is True
    assert await notifier.send_escalation(escalation) is True
    assert await notifier.send_alert(alert) is True

    assert [name for name, _ in first.calls] == ["customization", "escalation", "alert"]
    assert [name for name, _ in second.calls] == ["customization", "escalation", "alert"]


@pytest.mark.asyncio
async def test_composite_notifier_isolates_failure_and_exception() -> None:
    failing = RecordingNotifier(error=RuntimeError("boom"))
    false_notifier = RecordingNotifier(result=False)
    healthy = RecordingNotifier(result=True)
    notifier = CompositeNotifier((failing, false_notifier, healthy))

    assert await notifier.send_customization(CustomizationNotice("b1", "买家", "定制")) is True
    assert await notifier.send_escalation(EscalationNotice("b1", "买家", "原因")) is True
    assert await notifier.send_alert(AlertNotice("k", "标题", "详情")) is True

    assert len(failing.calls) == 3
    assert len(false_notifier.calls) == 3
    assert len(healthy.calls) == 3


@pytest.mark.asyncio
async def test_composite_notifier_all_failed_returns_false() -> None:
    failing = RecordingNotifier(error=RuntimeError("boom"))
    false_notifier = RecordingNotifier(result=False)
    notifier = CompositeNotifier((failing, false_notifier))

    assert await notifier.send_customization(CustomizationNotice("b1", "买家", "定制")) is False
    assert await notifier.send_escalation(EscalationNotice("b1", "买家", "原因")) is False
    assert await notifier.send_alert(AlertNotice("k", "标题", "详情")) is False
