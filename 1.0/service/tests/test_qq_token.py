"""QQ AppAccessToken 缓存测试。

覆盖：缓存命中、expires_in 字符串归一、提前刷新、并发只取一次、
失效后重取、失败落审计且**凭据不泄漏**。
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable

import httpx
import pytest

from core.audit import InMemoryAuditLog
from qq.token import AccessTokenError, AccessTokenManager

TOKEN_URL = "https://bots.example/app/getAppAccessToken"
SECRET = "super-secret-value"

Handler = Callable[[httpx.Request], httpx.Response] | Callable[
    [httpx.Request], Awaitable[httpx.Response]
]


class FakeClock:
    def __init__(self, start: float = 1000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def make_manager(
    handler: Handler,
    *,
    audit: InMemoryAuditLog | None = None,
    clock: FakeClock | None = None,
    refresh_margin: float = 60.0,
) -> AccessTokenManager:
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return AccessTokenManager(
        appid="app-1",
        secret=SECRET,
        token_url=TOKEN_URL,
        http=http,
        refresh_margin=refresh_margin,
        audit=audit,
        clock=clock or FakeClock(),
    )


async def test_token_is_cached_between_calls() -> None:
    calls: list[httpx.Request] = []
    audit = InMemoryAuditLog()

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, json={"access_token": "tok-1", "expires_in": "7200"})

    manager = make_manager(handler, audit=audit)

    assert await manager.get() == "tok-1"
    assert await manager.get() == "tok-1"

    assert len(calls) == 1
    assert "qq.token.fetched" in audit.events()


async def test_token_request_shape() -> None:
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(200, json={"access_token": "tok", "expires_in": "7200"})

    await make_manager(handler).get()

    request = captured[0]
    assert str(request.url) == TOKEN_URL
    assert request.method == "POST"
    body = json.loads(request.content)
    assert body == {"appId": "app-1", "clientSecret": SECRET}


async def test_token_refreshes_after_ttl_minus_margin() -> None:
    clock = FakeClock()
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(
            200, json={"access_token": f"tok-{len(calls)}", "expires_in": "100"}
        )

    manager = make_manager(handler, clock=clock, refresh_margin=60.0)

    assert await manager.get() == "tok-1"
    clock.advance(39)  # ttl = 100 - 60 = 40s，尚未过期
    assert await manager.get() == "tok-1"
    clock.advance(2)  # 越过 40s
    assert await manager.get() == "tok-2"
    assert len(calls) == 2


async def test_invalidate_forces_refetch() -> None:
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(200, json={"access_token": f"tok-{len(calls)}", "expires_in": "7200"})

    manager = make_manager(handler)
    assert await manager.get() == "tok-1"
    await manager.invalidate()
    assert await manager.get() == "tok-2"
    assert len(calls) == 2


async def test_concurrent_get_fetches_only_once() -> None:
    calls: list[int] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        await asyncio.sleep(0.01)
        return httpx.Response(200, json={"access_token": "tok", "expires_in": "7200"})

    manager = make_manager(handler)
    results = await asyncio.gather(*(manager.get() for _ in range(8)))

    assert set(results) == {"tok"}
    assert len(calls) == 1


async def test_http_error_raises_and_audits_without_secret() -> None:
    audit = InMemoryAuditLog()

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"code": 100016, "message": "invalid appid or secret"})

    manager = make_manager(handler, audit=audit)

    with pytest.raises(AccessTokenError, match="HTTP 401"):
        await manager.get()

    assert "qq.token.failed" in audit.events()
    dumped = json.dumps([entry.to_dict() for entry in audit.entries], ensure_ascii=False)
    assert SECRET not in dumped
    # 审计里只允许出现状态码与错误信息，不得回显请求体（含 secret）
    assert "invalid appid or secret" in dumped
    assert '"appId"' not in dumped


async def test_missing_access_token_is_an_error() -> None:
    audit = InMemoryAuditLog()

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"expires_in": "7200"})

    manager = make_manager(handler, audit=audit)
    with pytest.raises(AccessTokenError, match="access_token"):
        await manager.get()
    assert "qq.token.failed" in audit.events()


async def test_network_error_raises() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("boom", request=request)

    manager = make_manager(handler)
    with pytest.raises(AccessTokenError, match="网络错误"):
        await manager.get()
