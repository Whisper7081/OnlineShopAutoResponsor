from __future__ import annotations

import pytest

from core.audit import InMemoryAuditLog
from wecom.client import WecomClient


class FakeGateway:
    def __init__(self, responses: list[object]) -> None:
        self.responses = list(responses)
        self.calls = 0

    async def request(self, payload: str, *, req_id: str) -> dict[str, object]:
        self.calls += 1
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


@pytest.mark.asyncio
async def test_client_retries_transient_failures_and_reports_attempts() -> None:
    gateway = FakeGateway([TimeoutError(), {"errcode": 0}])
    audit = InMemoryAuditLog()
    client = WecomClient(gateway=gateway, audit=audit, max_attempts=3)  # type: ignore[arg-type]

    result = await client.send_markdown("chat-1", "hello")

    assert result.ok is True
    assert gateway.calls == 2
    assert "wecom.send.push" in audit.events()


@pytest.mark.asyncio
async def test_client_does_not_retry_client_error() -> None:
    gateway = FakeGateway([{"errcode": 40001}])
    audit = InMemoryAuditLog()
    client = WecomClient(gateway=gateway, audit=audit, max_attempts=3)  # type: ignore[arg-type]

    result = await client.send_markdown("chat-1", "hello")

    assert result.ok is False
    assert result.attempts == 1
    assert gateway.calls == 1
    assert "wecom.send.failed" in audit.events()
