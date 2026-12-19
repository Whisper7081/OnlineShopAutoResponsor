from __future__ import annotations

from types import SimpleNamespace

import pytest

from core.audit import InMemoryAuditLog
from wecom.worker import WecomWorker


class FakeGateway:
    def __init__(self, *payloads: dict[str, object]) -> None:
        self.payloads = payloads

    async def events(self):
        for payload in self.payloads:
            yield payload


class FakeClient:
    def __init__(self) -> None:
        self.replies: list[tuple[str, str]] = []

    async def respond(self, req_id: str, text: str) -> None:
        self.replies.append((req_id, text))


class FakeDispatcher:
    def __init__(self) -> None:
        self.events = []

    async def handle(self, event):
        self.events.append(event)
        return SimpleNamespace(reply=f"收到：{event.text}")


def message(msgid: str, content: str) -> dict[str, object]:
    return {
        "cmd": "aibot_msg_callback",
        "headers": {"req_id": f"req-{msgid}"},
        "body": {
            "msgid": msgid,
            "aibotid": "bot-1",
            "chatid": "chat-1",
            "chattype": "group",
            "from": {"userid": "user-1"},
            "msgtype": "text",
            "text": {"content": content},
        },
    }


@pytest.mark.asyncio
async def test_worker_dispatches_and_deduplicates_messages() -> None:
    gateway = FakeGateway(message("m1", "help"), message("m1", "help"))
    client = FakeClient()
    dispatcher = FakeDispatcher()
    audit = InMemoryAuditLog()
    worker = WecomWorker(
        gateway=gateway,
        client=client,
        dispatcher=dispatcher,
        audit=audit,
        target_chat_id="chat-1",
        bot_id="bot-1",
    )

    await worker.run()

    assert [event.event_id for event in dispatcher.events] == ["m1"]
    assert client.replies == [("req-m1", "收到：help")]
    assert "wecom.command.duplicate" in audit.events()


@pytest.mark.asyncio
async def test_worker_ignores_other_chat_and_callback_events() -> None:
    other = message("m2", "help")
    other["body"]["chatid"] = "other-chat"  # type: ignore[index]
    gateway = FakeGateway(
        other,
        {"cmd": "aibot_event_callback", "body": {"event": {"eventtype": "enter_chat"}}},
    )
    client = FakeClient()
    dispatcher = FakeDispatcher()
    worker = WecomWorker(
        gateway=gateway,
        client=client,
        dispatcher=dispatcher,
        audit=InMemoryAuditLog(),
        target_chat_id="chat-1",
        bot_id="bot-1",
    )

    await worker.run()

    assert dispatcher.events == []
    assert client.replies == []
