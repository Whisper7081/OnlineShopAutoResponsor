from __future__ import annotations

import json
from collections.abc import Callable

import httpx
import pytest

from wechat.bridge import WechatBridgeClient
from wechat.targets import WechatTarget, WechatTargetKind

TARGET = WechatTarget(kind=WechatTargetKind.ROOM, target="运营群")


def _client(handler: Callable[[httpx.Request], httpx.Response]) -> WechatBridgeClient:
    transport = httpx.MockTransport(handler)
    http = httpx.AsyncClient(transport=transport)
    return WechatBridgeClient(
        base_url="http://bridge.invalid",
        token="bridge-test-token",
        http=http,
        max_attempts=3,
        retry_delay=0.0,
    )


@pytest.mark.asyncio
async def test_bridge_send_posts_target_text_and_idempotency_key() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"ok": True, "deduplicated": False})

    client = _client(handler)
    result = await client.send(TARGET, "请人工接管", request_id="req-1")
    await client.aclose()

    assert result.ok is True
    assert result.attempts == 1
    assert result.request_id == "req-1"
    assert requests[0].url == httpx.URL("http://bridge.invalid/send")
    assert requests[0].headers["authorization"] == "Bearer bridge-test-token"
    assert json.loads(requests[0].content) == {
        "target_kind": "room",
        "target": "运营群",
        "text": "请人工接管",
        "request_id": "req-1",
    }


@pytest.mark.asyncio
async def test_bridge_send_retries_server_errors_with_same_request_id() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if len(requests) < 3:
            return httpx.Response(503)
        return httpx.Response(200, json={"ok": True})

    client = _client(handler)
    result = await client.send(TARGET, "hello", request_id="req-retry")
    await client.aclose()

    assert result.ok is True
    assert result.attempts == 3
    assert [json.loads(request.content)["request_id"] for request in requests] == [
        "req-retry",
        "req-retry",
        "req-retry",
    ]


@pytest.mark.asyncio
async def test_bridge_send_does_not_retry_client_errors() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(404, json={"error": "secret room-name"})

    client = _client(handler)
    result = await client.send(TARGET, "hello", request_id="req-404")
    await client.aclose()

    assert result.ok is False
    assert result.attempts == 1
    assert calls == 1
    assert result.error == "http_404"
    assert "secret" not in (result.error or "")


@pytest.mark.asyncio
async def test_bridge_send_maps_bridge_rejection_and_retries_network_error() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise httpx.ConnectError("bridge down", request=request)
        return httpx.Response(200, json={"ok": False, "error": "target_not_found"})

    client = _client(handler)
    result = await client.send(TARGET, "hello", request_id="req-reject")
    await client.aclose()

    assert result.ok is False
    assert result.attempts == 2
    assert result.error == "target_not_found"


@pytest.mark.asyncio
async def test_bridge_status_and_network_error_are_reported_without_details() -> None:
    def ok_handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/status"
        return httpx.Response(
            200,
            json={"ok": True, "logged_in": True, "ready": True, "error": None},
        )

    client = _client(ok_handler)
    status = await client.status()
    await client.aclose()
    assert status.ok is True
    assert status.logged_in is True
    assert status.ready is True
    assert status.error is None

    def fail_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("cannot reach bridge", request=request)

    client = _client(fail_handler)
    failed = await client.status()
    await client.aclose()
    assert failed.ok is False
    assert failed.logged_in is False
    assert failed.error == "ConnectError"


@pytest.mark.asyncio
async def test_bridge_send_rejects_target_outside_whitelist_without_http_request() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, json={"ok": True})

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    client = WechatBridgeClient(
        base_url="http://bridge.invalid",
        token="bridge-test-token",
        http=http,
        allowed_targets=(TARGET,),
    )
    other = WechatTarget(kind=WechatTargetKind.CONTACT, target="未授权联系人")

    result = await client.send(other, "不应发出", request_id="req-blocked")
    await client.aclose()

    assert result.ok is False
    assert result.attempts == 0
    assert result.error == "target_not_allowed"
    assert calls == 0


@pytest.mark.asyncio
async def test_bridge_logout_requires_token_and_maps_failure() -> None:
    requests: list[httpx.Request] = []

    def ok_handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"ok": True, "logged_in": False})

    client = _client(ok_handler)
    result = await client.logout()
    await client.aclose()

    assert result.ok is True
    assert requests[0].method == "POST"
    assert requests[0].url.path == "/logout"
    assert requests[0].headers["authorization"] == "Bearer bridge-test-token"

    def fail_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(502, json={"ok": False, "error": "logout_failed"})

    client = _client(fail_handler)
    failed = await client.logout()
    await client.aclose()
    assert failed.ok is False
    assert failed.error == "http_502"
