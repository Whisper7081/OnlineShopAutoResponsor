from __future__ import annotations

import pytest

from core.audit import InMemoryAuditLog
from core.notify import AlertNotice, CustomizationNotice, EscalationNotice
from wechat.notify import (
    WechatNotifier,
    format_alert,
    format_customization,
    format_escalation,
)
from wechat.ports import WechatSendResult, WechatStatus
from wechat.targets import WechatTarget, WechatTargetKind

ROOM = WechatTarget(kind=WechatTargetKind.ROOM, target="运营群-secret")
CONTACT = WechatTarget(kind=WechatTargetKind.CONTACT, target="老板-secret")


class FakeBridge:
    def __init__(self, *, fail_targets: tuple[WechatTarget, ...] = ()) -> None:
        self.sent: list[tuple[WechatTarget, str, str | None]] = []
        self.urgent: list[bool] = []
        self.fail_targets = fail_targets
        self.raise_exc: Exception | None = None
        self.closed = False
        self.status_result = WechatStatus(ok=True, logged_in=True, ready=True)

    async def send(
        self,
        target: WechatTarget,
        text: str,
        *,
        request_id: str | None = None,
        urgent: bool = False,
    ) -> WechatSendResult:
        if self.raise_exc is not None:
            raise self.raise_exc
        self.sent.append((target, text, request_id))
        self.urgent.append(urgent)
        return WechatSendResult(
            ok=target not in self.fail_targets,
            attempts=1,
            request_id=request_id or "missing",
            error="send_failed" if target in self.fail_targets else None,
        )

    async def status(self) -> WechatStatus:
        return self.status_result

    async def aclose(self) -> None:
        self.closed = True


@pytest.mark.asyncio
async def test_notifier_sends_escalation_to_room_and_contact() -> None:
    bridge = FakeBridge()
    audit = InMemoryAuditLog()
    notifier = WechatNotifier(client=bridge, targets=(ROOM, CONTACT), audit=audit)

    ok = await notifier.send_escalation(
        EscalationNotice(
            buyer_id="buyer-1",
            buyer_nick="小明",
            reason="guard:price",
            last_message="能便宜点吗",
        )
    )

    assert ok is True
    assert [item[0] for item in bridge.sent] == [ROOM, CONTACT]
    assert bridge.urgent == [True, True]
    assert len({item[2] for item in bridge.sent}) == 2
    assert all("【个人微信·捞人】" in item[1] for item in bridge.sent)
    assert all("能便宜点吗" in item[1] for item in bridge.sent)
    assert audit.events().count("wechat.notify") == 2
    serialized = " ".join(str(entry.to_dict()) for entry in audit.read_all())
    assert "运营群-secret" not in serialized
    assert "老板-secret" not in serialized
    assert "能便宜点吗" not in " ".join(entry.summary for entry in audit.read_all())


@pytest.mark.asyncio
async def test_notifier_succeeds_if_one_target_delivered() -> None:
    bridge = FakeBridge(fail_targets=(ROOM,))
    audit = InMemoryAuditLog()
    notifier = WechatNotifier(client=bridge, targets=(ROOM, CONTACT), audit=audit)

    ok = await notifier.send_customization(
        CustomizationNotice(
            buyer_id="buyer-1",
            buyer_nick="小明",
            text="想定制刻字",
            image_urls=("https://img.example/1.jpg",),
        )
    )

    assert ok is True
    assert "wechat.notify.failed" in audit.events()
    assert "wechat.notify" in audit.events()


@pytest.mark.asyncio
async def test_notifier_returns_false_when_all_targets_fail_or_raise() -> None:
    bridge = FakeBridge()  # type: ignore[assignment]
    audit = InMemoryAuditLog()
    notifier = WechatNotifier(client=bridge, targets=(ROOM,), audit=audit)
    bridge.raise_exc = RuntimeError("bridge down")

    ok = await notifier.send_alert(AlertNotice(kind="test", title="告警", detail="详情"))

    assert ok is False
    assert audit.events() == ["wechat.notify.failed"]
    assert all("bridge down" not in entry.summary for entry in audit.read_all())


def test_formatters_include_facts_and_honor_limit() -> None:
    escalation = format_escalation(
        EscalationNotice(
            buyer_id="buyer-1",
            buyer_nick="",
            reason="llm_error: Timeout",
            last_message="在吗",
        ),
        text_limit=200,
    )
    customization = format_customization(
        CustomizationNotice(
            buyer_id="buyer-1",
            buyer_nick="小明",
            text="定制",
            image_urls=("a", "b", "c", "d"),
        ),
        text_limit=500,
    )
    alert = format_alert(AlertNotice(kind="x", title="异常", detail="仅告警"), text_limit=100)

    assert "llm_error: Timeout" in escalation
    assert "（昵称未获取）" in escalation
    assert "其余 1 张省略" in customization
    assert "请人工确认" in alert
    assert len(format_escalation(EscalationNotice("b", "n", "r"), text_limit=20)) == 20
