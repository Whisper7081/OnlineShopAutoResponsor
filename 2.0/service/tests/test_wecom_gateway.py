from __future__ import annotations

import asyncio
import json

import pytest

from core.audit import InMemoryAuditLog
from wecom.gateway import WecomGateway


class FakeSocket:
    def __init__(self, incoming: list[object]) -> None:
        self.incoming = list(incoming)
        self.sent: list[str] = []
        self.closed = False

    async def recv(self) -> str | bytes:
        item = self.incoming.pop(0)
        if isinstance(item, Exception):
            raise item
        return str(item)

    async def send(self, message: str) -> None:
        self.sent.append(message)

    async def close(self) -> None:
        self.closed = True


def callback(cmd: str, *, req_id: str = "", body: dict[str, object] | None = None) -> str:
    return json.dumps({"cmd": cmd, "headers": {"req_id": req_id}, "body": body or {}})


@pytest.mark.asyncio
async def test_gateway_subscribes_and_yields_callbacks() -> None:
    socket = FakeSocket(
        [
            callback("aibot_subscribe", req_id="subscribe-id"),
            callback("aibot_msg_callback", req_id="message-id"),
            callback(
                "aibot_event_callback",
                body={"event": {"event_type": "disconnected_event"}},
            ),
        ]
    )
    audit = InMemoryAuditLog()
    gateway = WecomGateway(
        bot_id="bot-1",
        secret="secret-value",
        audit=audit,
        connect=lambda _url: _connected(socket),
        base_backoff=0,
        max_backoff=0,
    )

    run_task = asyncio.create_task(gateway.run())
    event = await asyncio.wait_for(anext(gateway.events()), timeout=1)
    await run_task

    assert event["cmd"] == "aibot_msg_callback"
    subscribe = json.loads(socket.sent[0])
    assert subscribe["cmd"] == "aibot_subscribe"
    assert subscribe["body"] == {"bot_id": "bot-1", "secret": "secret-value"}
    assert gateway.last_disconnect_reason == "disconnected_event"
    assert socket.closed is True
    assert all("secret-value" not in entry.summary for entry in audit.read_all())


async def _connected(socket: FakeSocket) -> FakeSocket:
    return socket


@pytest.mark.asyncio
async def test_gateway_marks_repeated_heartbeat_timeouts() -> None:
    socket = FakeSocket([TimeoutError(), TimeoutError()])
    gateway = WecomGateway(
        bot_id="bot-1",
        secret="secret",
        audit=InMemoryAuditLog(),
        heartbeat_seconds=0.01,
    )

    with pytest.raises(TimeoutError, match="心跳超时"):
        await gateway._read_loop(socket)

    assert len(socket.sent) == 1
    assert json.loads(socket.sent[0])["cmd"] == "ping"
