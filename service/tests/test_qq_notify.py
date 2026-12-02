"""通知链路测试：三个模板的必填要素、截断、发送失败落审计、不抛异常。"""

from __future__ import annotations

import json

import pytest

from core.audit import InMemoryAuditLog
from core.notify import AlertNotice, CustomizationNotice, EscalationNotice
from qq.notify import (
    QQGroupNotifier,
    format_alert,
    format_customization,
    format_escalation,
)
from tests.fakes import RecordingQQBotClient

GROUP = "group-1"


def customization() -> CustomizationNotice:
    return CustomizationNotice(
        buyer_id="buyer-1",
        buyer_nick="小明",
        text="我想定制一个刻字钱包",
        item_id="item-9",
        image_urls=("https://img.example/1.jpg", "https://img.example/2.jpg"),
        msg_id="m-1",
    )


def escalation() -> EscalationNotice:
    return EscalationNotice(
        buyer_id="buyer-1",
        buyer_nick="小明",
        reason="guard:price_commitment",
        last_message="能便宜点吗",
        item_id="item-9",
        msg_id="m-2",
    )


def test_customization_template_has_required_fields() -> None:
    text = format_customization(customization())

    assert "定制订单" in text
    assert "小明" in text
    assert "buyer-1" in text
    assert "item-9" in text
    assert "我想定制一个刻字钱包" in text
    assert "2 张" in text
    assert "https://img.example/1.jpg" in text
    assert "不承诺价格" in text


def test_customization_without_images_and_text() -> None:
    text = format_customization(
        CustomizationNotice(buyer_id="b-2", buyer_nick="", text="")
    )
    assert "（昵称未获取）" in text
    assert "（仅发送了图片/附件）" in text
    assert "未提供" in text


def test_escalation_template_has_required_fields() -> None:
    text = format_escalation(escalation())

    assert "捞人" in text
    assert "guard:price_commitment" in text
    assert "能便宜点吗" in text
    assert "resume buyer-1" in text


def test_alert_template_says_no_auto_action() -> None:
    text = format_alert(
        AlertNotice(
            kind="abnormal",
            title="疑似脱离平台交易",
            detail="买家要求加微信",
            target="buyer-1",
        )
    )

    assert "告警" in text
    assert "疑似脱离平台交易" in text
    assert "不自动处置" in text
    assert "buyer-1" in text


def test_templates_are_truncated_to_limit() -> None:
    long_notice = CustomizationNotice(
        buyer_id="b" * 200, buyer_nick="n" * 200, text="x" * 500, item_id="i" * 100
    )
    for text in (
        format_customization(long_notice, text_limit=50),
        format_escalation(
            EscalationNotice(buyer_id="b" * 200, buyer_nick="n" * 200, reason="r" * 300),
            text_limit=50,
        ),
        format_alert(AlertNotice(kind="k", title="t" * 200), text_limit=50),
    ):
        assert len(text) <= 50
        assert text.endswith("…")


async def test_notifier_sends_and_audits() -> None:
    audit = InMemoryAuditLog()
    client = RecordingQQBotClient()
    notifier = QQGroupNotifier(client=client, group_openid=GROUP, audit=audit)

    assert await notifier.send_customization(customization()) is True
    assert await notifier.send_escalation(escalation()) is True
    assert await notifier.send_alert(AlertNotice(kind="k", title="异常"))

    assert len(client.sent_texts) == 3
    assert all(group == GROUP for group, _ in client.sent)
    notifications = [entry for entry in audit.entries if entry.event == "qq.notify"]
    assert [entry.extra["kind"] for entry in notifications] == [
        "customization",
        "escalation",
        "alert",
    ]
    assert all(entry.result == "ok" for entry in notifications)


async def test_notifier_reports_failed_send() -> None:
    audit = InMemoryAuditLog()
    client = RecordingQQBotClient(fail=True)
    notifier = QQGroupNotifier(client=client, group_openid=GROUP, audit=audit)

    assert await notifier.send_escalation(escalation()) is False

    entry = next(entry for entry in audit.entries if entry.event == "qq.notify")
    assert entry.result == "failed"
    assert entry.extra["attempts"] == "3"
    assert entry.extra["error"]


async def test_notifier_swallows_client_exception() -> None:
    audit = InMemoryAuditLog()
    client = RecordingQQBotClient(raise_exc=RuntimeError("socket closed"))
    notifier = QQGroupNotifier(client=client, group_openid=GROUP, audit=audit)

    assert await notifier.send_alert(AlertNotice(kind="k", title="异常")) is False

    entry = next(entry for entry in audit.entries if entry.event == "qq.notify")
    assert entry.result == "failed"
    assert "RuntimeError" in entry.summary
    dumped = json.dumps([item.to_dict() for item in audit.entries], ensure_ascii=False)
    assert "secret" not in dumped.lower()


def test_notifier_requires_group_openid() -> None:
    client = RecordingQQBotClient()
    with pytest.raises(ValueError, match="group_openid"):
        QQGroupNotifier(client=client, group_openid="", audit=InMemoryAuditLog())


async def test_customization_sends_images_as_media_then_text() -> None:
    """定制通知先把买家图真发到群里，再发文字摘要；图片成功/失败都落审计。"""
    audit = InMemoryAuditLog()
    client = RecordingQQBotClient()
    notifier = QQGroupNotifier(client=client, group_openid=GROUP, audit=audit)

    assert await notifier.send_customization(customization()) is True

    assert client.sent_images == ["https://img.example/1.jpg", "https://img.example/2.jpg"]
    assert len(client.sent_texts) == 1
    image_entries = [entry for entry in audit.entries if entry.event == "qq.notify.image"]
    assert len(image_entries) == 2
    assert all(entry.result == "ok" for entry in image_entries)
    dumped = json.dumps([entry.to_dict() for entry in audit.entries], ensure_ascii=False)
    assert "https://img.example" not in dumped  # 审计只记结果，不落图片 URL


async def test_customization_image_failure_still_sends_text() -> None:
    class ImageFailingClient(RecordingQQBotClient):
        async def send_group_image(
            self,
            image_url: str,
            *,
            group_openid: str | None = None,
            reply_to_msg_id: str | None = None,
            msg_seq: int = 1,
        ) -> object:
            raise RuntimeError("图片下载失败")

    audit = InMemoryAuditLog()
    client = ImageFailingClient()
    notifier = QQGroupNotifier(client=client, group_openid=GROUP, audit=audit)

    assert await notifier.send_customization(customization()) is True

    assert len(client.sent_texts) == 1  # 文字仍然发出
    image_entries = [entry for entry in audit.entries if entry.event == "qq.notify.image"]
    assert len(image_entries) == 2
    assert all(entry.result == "failed" for entry in image_entries)
    assert "RuntimeError" in (image_entries[0].extra["error"] or "")


async def test_customization_caps_media_images() -> None:
    from qq.notify import MAX_SENT_IMAGES

    audit = InMemoryAuditLog()
    client = RecordingQQBotClient()
    notifier = QQGroupNotifier(client=client, group_openid=GROUP, audit=audit)
    notice = CustomizationNotice(
        buyer_id="buyer-1",
        buyer_nick="小明",
        text="定制",
        image_urls=tuple(f"https://img.example/{index}.jpg" for index in range(5)),
    )

    await notifier.send_customization(notice)

    assert len(client.sent_images) == MAX_SENT_IMAGES
