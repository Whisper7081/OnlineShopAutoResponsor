from __future__ import annotations

import json

import httpx
import pytest

from core.audit import InMemoryAuditLog
from core.notify import AlertNotice, CustomizationNotice, EscalationNotice
from wecom.client import WecomSendOutcome
from wecom.notify import WecomBotNotifier, WecomWebhookNotifier


@pytest.mark.asyncio
async def test_webhook_notifier_posts_markdown_and_audits() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"errcode": 0})

    audit = InMemoryAuditLog()
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        notifier = WecomWebhookNotifier(
            webhook_url="https://example.invalid/hook?key=secret",
            audit=audit,
            http=http,
        )
        ok = await notifier.send_alert(AlertNotice(kind="test", title="告警", detail="详情"))

    assert ok is True
    assert requests[0].url.query == b"key=secret"
    body = json.loads(requests[0].content)
    assert body == {
        "msgtype": "markdown",
        "markdown": {"content": "【告警】告警\n详情\n仅告警，请人工确认。"},
    }
    assert "wecom.notify" in audit.events()
    assert all("secret" not in entry.summary for entry in audit.read_all())


@pytest.mark.asyncio
async def test_webhook_notifier_stops_after_twenty_messages_per_minute() -> None:
    calls = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, json={"errcode": 0})

    audit = InMemoryAuditLog()
    clock_value = 100.0

    def clock() -> float:
        return clock_value

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        notifier = WecomWebhookNotifier(
            webhook_url="https://example.invalid/hook", audit=audit, http=http, clock=clock
        )
        results = [
            await notifier.send_customization(
                CustomizationNotice(buyer_id="b", buyer_nick="买家", text="定制")
            )
            for _ in range(21)
        ]

    assert sum(results) == 20
    assert calls == 20
    assert "wecom.notify.failed" in audit.events()


class FakeBotClient:
    def __init__(self, outcome: WecomSendOutcome) -> None:
        self.outcome = outcome
        self.calls: list[tuple[str, str]] = []

    async def send_markdown(self, chat_id: str, text: str) -> WecomSendOutcome:
        self.calls.append((chat_id, text))
        return self.outcome


@pytest.mark.asyncio
async def test_bot_notifier_sends_to_configured_chat() -> None:
    audit = InMemoryAuditLog()
    client = FakeBotClient(WecomSendOutcome(ok=True))
    notifier = WecomBotNotifier(client=client, target_chat_id="chat-1", audit=audit)  # type: ignore[arg-type]

    ok = await notifier.send_escalation(
        EscalationNotice(buyer_id="buyer-1", buyer_nick="买家", reason="需人工确认")
    )

    assert ok is True
    assert client.calls[0][0] == "chat-1"
    assert "resume buyer-1" in client.calls[0][1]
    assert "wecom.notify" in audit.events()
