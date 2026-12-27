"""LLM 客户端测试：成功解析、500 重试、400 立即失败、非法响应、网络重试。"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from agent.llm import ChatTurn, HttpLLMClient, LLMError

API_KEY = "sk-test-123"
BASE_URL = "https://llm.example.test/v1/"
Handler = Callable[[httpx.Request], httpx.Response]


def _ok(content: str) -> dict[str, Any]:
    return {"choices": [{"message": {"role": "assistant", "content": content}}]}


def _client(handler: Handler, api_key: str | SecretStr = API_KEY) -> HttpLLMClient:
    return HttpLLMClient(
        api_key=api_key,
        base_url=BASE_URL,
        model="deepseek-chat",
        transport=httpx.MockTransport(handler),
    )


async def test_complete_success_parses_and_strips() -> None:
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["method"] = request.method
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("Authorization")
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json=_ok("  您好，这款可以的。 \n"))

    client = _client(handler)
    try:
        text = await client.complete(
            system="SYSTEM PROMPT",
            turns=[
                ChatTurn(role="user", content="在吗"),
                ChatTurn(role="assistant", content="在的"),
                ChatTurn(role="user", content="有现货吗"),
            ],
        )
    finally:
        await client.aclose()

    assert text == "您好，这款可以的。"
    assert seen["method"] == "POST"
    assert seen["url"] == "https://llm.example.test/v1/chat/completions"
    assert "/v1//chat" not in seen["url"]
    assert seen["auth"] == f"Bearer {API_KEY}"
    body = seen["body"]
    assert body["model"] == "deepseek-chat"
    assert body["temperature"] == 0.3
    assert body["messages"] == [
        {"role": "system", "content": "SYSTEM PROMPT"},
        {"role": "user", "content": "在吗"},
        {"role": "assistant", "content": "在的"},
        {"role": "user", "content": "有现货吗"},
    ]


@pytest.mark.parametrize("base_url", [BASE_URL, BASE_URL.rstrip("/")])
async def test_base_url_slash_is_normalized(base_url: str) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "https://llm.example.test/v1/chat/completions"
        return httpx.Response(200, json=_ok("好"))

    client = HttpLLMClient(
        api_key=API_KEY,
        base_url=base_url,
        model="deepseek-chat",
        transport=httpx.MockTransport(handler),
    )
    try:
        assert await client.complete(system="SYS", turns=[]) == "好"
    finally:
        await client.aclose()


@pytest.mark.parametrize("api_key", [API_KEY, SecretStr(API_KEY)], ids=["str", "secretstr"])
async def test_api_key_accepts_str_and_secretstr(api_key: str | SecretStr) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("Authorization") == f"Bearer {API_KEY}"
        return httpx.Response(200, json=_ok("好"))

    client = _client(handler, api_key=api_key)
    try:
        assert await client.complete(system="SYS", turns=[]) == "好"
    finally:
        await client.aclose()


async def test_retries_on_500_then_succeeds() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(500, json={"error": "internal"})
        return httpx.Response(200, json=_ok("重试后成功"))

    client = _client(handler)
    try:
        text = await client.complete(system="SYS", turns=[])
    finally:
        await client.aclose()

    assert text == "重试后成功"
    assert calls == 2


async def test_4xx_fails_fast_without_retry() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(400, json={"error": "bad request"})

    client = _client(handler)
    try:
        with pytest.raises(LLMError, match="400"):
            await client.complete(system="SYS", turns=[])
    finally:
        await client.aclose()

    assert calls == 1, "4xx 不允许重试"


async def test_network_error_is_retried() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise httpx.ConnectError("connection refused", request=request)
        return httpx.Response(200, json=_ok("网络恢复"))

    client = _client(handler)
    try:
        text = await client.complete(system="SYS", turns=[])
    finally:
        await client.aclose()

    assert text == "网络恢复"
    assert calls == 2


async def test_invalid_json_raises_llm_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"this is not json")

    client = _client(handler)
    try:
        with pytest.raises(LLMError, match="JSON"):
            await client.complete(system="SYS", turns=[])
    finally:
        await client.aclose()


@pytest.mark.parametrize(
    "payload",
    [
        [],
        {"foo": "bar"},
        {"choices": []},
        {"choices": [{"message": {"content": "   "}}]},
        {"choices": [{"message": {}}]},
        {"choices": [{"message": "not-an-object"}]},
    ],
)
async def test_malformed_payload_raises_llm_error(payload: object) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=payload)

    client = _client(handler)
    try:
        with pytest.raises(LLMError):
            await client.complete(system="SYS", turns=[])
    finally:
        await client.aclose()


async def test_empty_system_prompt_rejected() -> None:
    def handler(request: httpx.Request) -> httpx.Response:  # pragma: no cover - 不应被调用
        raise AssertionError("空 system prompt 不得发起请求")

    client = _client(handler)
    try:
        with pytest.raises(LLMError, match="system"):
            await client.complete(system="   ", turns=[])
    finally:
        await client.aclose()


@pytest.mark.parametrize(
    "kwargs",
    [
        {"api_key": "", "base_url": BASE_URL, "model": "m"},
        {"api_key": API_KEY, "base_url": "  ", "model": "m"},
        {"api_key": API_KEY, "base_url": BASE_URL, "model": "  "},
    ],
)
def test_invalid_construction_raises(kwargs: dict[str, str]) -> None:
    with pytest.raises(LLMError):
        HttpLLMClient(**kwargs)
