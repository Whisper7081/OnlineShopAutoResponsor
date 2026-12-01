"""WebSocket 网关测试：握手/Identify、心跳、事件产出、断线重连 Resume、token 失效重取。

用本地 `websockets` 服务模拟官方网关，**不触网**。
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

from websockets.asyncio.server import serve

from core.audit import InMemoryAuditLog
from qq.dispatcher import CommandDispatcher
from qq.gateway import INTENT_GROUP_AND_C2C, GatewayEvent, QQGateway
from qq.notify import QQGroupNotifier
from qq.runtime import QQRuntime
from qq.token import AccessTokenError
from qq.ws_worker import QQWebSocketWorker
from session.machine import SessionMachine
from session.models import SessionState
from tests.fakes import RecordingQQBotClient

GROUP = "g1"
ADMIN = "a1"


class FakeTokens:
    def __init__(self, token: str = "tok-1", *, fail_times: int = 0) -> None:
        self.token = token
        self.fail_times = fail_times
        self.gets = 0
        self.invalidations = 0

    async def get(self) -> str:
        self.gets += 1
        if self.fail_times > 0:
            self.fail_times -= 1
            raise AccessTokenError("token 不可用")
        return self.token

    async def invalidate(self) -> None:
        self.invalidations += 1


def _url(server: Any) -> str:
    port = server.sockets[0].getsockname()[1]
    return f"ws://127.0.0.1:{port}"


def _hello(interval_ms: int = 30_000) -> str:
    return json.dumps({"op": 10, "d": {"heartbeat_interval": interval_ms}})


def _ready(seq: int, session_id: str = "sess-1") -> str:
    return json.dumps({"op": 0, "s": seq, "t": "READY", "d": {"session_id": session_id}})


def _group_message(
    seq: int, content: str, event_id: str = "evt-1", group: str = GROUP
) -> str:
    return json.dumps(
        {
            "op": 0,
            "s": seq,
            "t": "GROUP_AT_MESSAGE_CREATE",
            "id": event_id,
            "d": {
                "id": event_id,
                "content": content,
                "group_openid": group,
                "author": {"member_openid": ADMIN, "id": ADMIN},
            },
        }
    )


async def _collect(gateway: QQGateway, count: int, budget: float = 5.0) -> list[GatewayEvent]:
    events: list[GatewayEvent] = []

    async def run() -> None:
        async for event in gateway.events():
            events.append(event)
            if len(events) >= count:
                return

    await asyncio.wait_for(run(), timeout=budget)
    return events


def _gateway(tokens: FakeTokens, audit: InMemoryAuditLog, url: str) -> QQGateway:
    return QQGateway(
        token_provider=tokens,
        audit=audit,
        url=url,
        base_backoff=0.0,
    )


async def test_gateway_identifies_emits_events_and_heartbeats() -> None:
    audit = InMemoryAuditLog()
    tokens = FakeTokens()
    received: list[dict[str, Any]] = []

    async def handler(ws: Any) -> None:
        await ws.send(_hello(60))
        received.append(json.loads(await asyncio.wait_for(ws.recv(), 2)))  # Identify
        received.append(json.loads(await asyncio.wait_for(ws.recv(), 2)))  # 心跳
        await ws.send(_ready(1))
        await ws.send(_group_message(2, "/status buyer-1"))
        await ws.close()

    server = await serve(handler, "127.0.0.1", 0)
    url = _url(server)
    gateway = _gateway(tokens, audit, url)
    try:
        events = await _collect(gateway, 2)
    finally:
        server.close()
        await server.wait_closed()

    assert [event.event_type for event in events] == ["READY", "GROUP_AT_MESSAGE_CREATE"]
    assert events[1].event_id == "evt-1"
    assert events[1].data["content"] == "/status buyer-1"
    assert events[1].data["group_openid"] == GROUP

    identify = received[0]
    assert identify["op"] == 2
    assert identify["d"]["token"] == "QQBot tok-1"
    assert identify["d"]["intents"] == INTENT_GROUP_AND_C2C
    assert identify["d"]["shard"] == [0, 1]
    assert received[1]["op"] == 1  # 心跳
    assert {"qq.ws.connected", "qq.ws.identified", "qq.ws.ready"} <= set(audit.events())
    assert tokens.gets == 1
    # 观测字段（供 /api/qq/status 使用）
    assert gateway.last_event_at is not None
    assert gateway.connected is False  # 消费方已退出，连接已释放
    assert gateway.last_error is None


async def test_gateway_resumes_existing_session_after_disconnect() -> None:
    audit = InMemoryAuditLog()
    tokens = FakeTokens()
    authentications: list[dict[str, Any]] = []

    async def handler(ws: Any) -> None:
        await ws.send(_hello())
        auth: dict[str, Any] = json.loads(await asyncio.wait_for(ws.recv(), 2))
        authentications.append(auth)
        if len(authentications) == 1:
            await ws.send(_ready(1))
            await ws.send(_group_message(2, "/status buyer-1"))
            await ws.close()  # 正常断开 → 触发重连
            return
        await ws.send(_ready(3))

    server = await serve(handler, "127.0.0.1", 0)
    url = _url(server)
    try:
        events = await _collect(_gateway(tokens, audit, url), 3)
    finally:
        server.close()
        await server.wait_closed()

    assert [event.event_type for event in events] == [
        "READY",
        "GROUP_AT_MESSAGE_CREATE",
        "READY",
    ]
    assert len(authentications) == 2
    assert authentications[0]["op"] == 2
    resume = authentications[1]
    assert resume["op"] == 6
    assert resume["d"]["session_id"] == "sess-1"
    assert resume["d"]["seq"] == 2
    assert "qq.ws.closed" in audit.events()


async def test_token_invalid_close_code_refreshes_token() -> None:
    audit = InMemoryAuditLog()
    tokens = FakeTokens()
    authentications: list[dict[str, Any]] = []

    async def handler(ws: Any) -> None:
        await ws.send(_hello())
        authentications.append(json.loads(await asyncio.wait_for(ws.recv(), 2)))
        if len(authentications) == 1:
            await ws.close(code=4006, reason="invalid token")
            return
        await ws.send(_ready(1))

    server = await serve(handler, "127.0.0.1", 0)
    url = _url(server)
    try:
        events = await _collect(_gateway(tokens, audit, url), 1)
    finally:
        server.close()
        await server.wait_closed()

    assert events[0].event_type == "READY"
    assert tokens.invalidations == 1
    # token 失效会清 session，第二次仍是 Identify
    assert [auth["op"] for auth in authentications] == [2, 2]
    assert "qq.ws.error" in audit.events()


async def test_token_failure_is_retried_without_crashing() -> None:
    audit = InMemoryAuditLog()
    tokens = FakeTokens(fail_times=1)

    async def handler(ws: Any) -> None:
        await ws.send(_hello())
        await asyncio.wait_for(ws.recv(), 2)  # Identify
        await ws.send(_ready(1))

    server = await serve(handler, "127.0.0.1", 0)
    url = _url(server)
    try:
        events = await _collect(_gateway(tokens, audit, url), 1)
    finally:
        server.close()
        await server.wait_closed()

    assert events[0].event_type == "READY"
    assert tokens.gets == 2
    assert "qq.ws.token_failed" in audit.events()


async def _wait_for(predicate: Any, budget: float = 5.0) -> None:
    deadline = asyncio.get_running_loop().time() + budget
    while asyncio.get_running_loop().time() < deadline:
        if await predicate():
            return
        await asyncio.sleep(0.02)
    raise AssertionError("等待条件超时")


async def _is_paused(machine: SessionMachine, buyer_id: str) -> bool:
    return (await machine.get(buyer_id)).state is SessionState.PAUSED


async def test_websocket_worker_executes_group_command(
    machine: SessionMachine, audit: InMemoryAuditLog
) -> None:
    """端到端：本地假网关 → 网关客户端 → worker → 指令派发 → 群回复。"""
    qq_client = RecordingQQBotClient()
    notifier = QQGroupNotifier(client=qq_client, group_openid=GROUP, audit=audit)
    runtime = QQRuntime(
        client=qq_client,
        notifier=notifier,
        dispatcher=CommandDispatcher(
            machine=machine,
            admin_ids=frozenset({ADMIN}),
            audit=audit,
            notifier=notifier,
        ),
        group_openid=GROUP,
        token_manager=None,  # type: ignore[arg-type]  # 测试不涉及 token
    )
    tokens = FakeTokens()

    async def handler(ws: Any) -> None:
        await ws.send(_hello())
        await asyncio.wait_for(ws.recv(), 2)  # Identify
        await ws.send(_ready(1))
        await ws.send(_group_message(2, "/pause buyer-ws", event_id="evt-ws-1"))
        try:
            while True:
                await ws.recv()
        except Exception:  # 连接被关闭
            return

    server = await serve(handler, "127.0.0.1", 0)
    url = _url(server)
    gateway = QQGateway(
        token_provider=tokens,
        audit=audit,
        url=url,
        base_backoff=0.0,
    )
    worker = QQWebSocketWorker(gateway=gateway, runtime=runtime, audit=audit)
    task = worker.start()
    try:
        await _wait_for(lambda: _is_paused(machine, "buyer-ws"))
    finally:
        worker.stop()
        await QQWebSocketWorker.stop_task(task)
        server.close()
        await server.wait_closed()

    assert (await machine.get("buyer-ws")).state is SessionState.PAUSED
    assert any("已暂停" in text for text in qq_client.sent_texts)
    assert "qq.command" in audit.events()
