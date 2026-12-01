"""QQ 群消息发送测试：请求形状、≤3 次重试、401 换 token、非重试错误、文本截断、审计。"""

from __future__ import annotations

import json

import httpx

from core.audit import InMemoryAuditLog
from qq.client import HARD_MAX_ATTEMPTS, HttpQQBotClient

TOKEN_URL = "https://bots.example/app/getAppAccessToken"
API_BASE = "https://api.example"
GROUP = "group-1"
SECRET = "super-secret-value"


async def _noop_sleep(_: float) -> None:
    return


class Harness:
    def __init__(self) -> None:
        self.token_calls = 0
        self.token_status = 200
        self.send_calls: list[httpx.Request] = []
        self.send_statuses: list[int] = [200]
        self.raise_on_send: Exception | None = None

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/app/getAppAccessToken":
            self.token_calls += 1
            if self.token_status != 200:
                return httpx.Response(self.token_status, json={"code": 1, "message": "bad"})
            return httpx.Response(
                200,
                json={"access_token": f"tok-{self.token_calls}", "expires_in": "7200"},
            )
        self.send_calls.append(request)
        if self.raise_on_send is not None:
            raise self.raise_on_send
        status = (
            self.send_statuses.pop(0) if len(self.send_statuses) > 1 else self.send_statuses[0]
        )
        if 200 <= status < 300:
            return httpx.Response(200, json={"id": f"m-{len(self.send_calls)}"})
        return httpx.Response(status, json={"code": 40001, "message": "nope"})

    def body(self, index: int = 0) -> dict[str, object]:
        return json.loads(self.send_calls[index].content)


def make_client(
    harness: Harness,
    audit: InMemoryAuditLog,
    *,
    max_attempts: int = 3,
    text_limit: int = 800,
) -> HttpQQBotClient:
    http = httpx.AsyncClient(transport=httpx.MockTransport(harness.handler))
    return HttpQQBotClient(
        api_base=API_BASE,
        group_openid=GROUP,
        audit=audit,
        appid="app-1",
        secret=SECRET,
        token_url=TOKEN_URL,
        http=http,
        max_attempts=max_attempts,
        text_limit=text_limit,
        retry_backoff_seconds=0.0,
        sleep=_noop_sleep,
    )


async def test_send_group_message_success() -> None:
    audit = InMemoryAuditLog()
    harness = Harness()
    client = make_client(harness, audit)

    outcome = await client.send_group_message("【捞人】请人工接管")

    assert outcome.ok is True
    assert outcome.attempts == 1
    assert outcome.message_id == "m-1"
    request = harness.send_calls[0]
    assert str(request.url) == f"{API_BASE}/v2/groups/{GROUP}/messages"
    assert request.headers["Authorization"] == "QQBot tok-1"
    assert harness.body() == {"content": "【捞人】请人工接管", "msg_type": 0}
    assert "qq.send" in audit.events()
    await client.aclose()


async def test_retries_on_5xx_and_succeeds() -> None:
    audit = InMemoryAuditLog()
    harness = Harness()
    harness.send_statuses = [500, 502, 200]
    client = make_client(harness, audit)

    outcome = await client.send_group_message("告警")

    assert outcome.ok is True
    assert outcome.attempts == 3
    assert len(harness.send_calls) == 3
    assert audit.events().count("qq.send.retry") == 2
    await client.aclose()


async def test_gives_up_after_three_attempts_and_audits() -> None:
    audit = InMemoryAuditLog()
    harness = Harness()
    harness.send_statuses = [500]
    client = make_client(harness, audit, max_attempts=5)  # 超过硬上限也只试 3 次

    outcome = await client.send_group_message("告警")

    assert outcome.ok is False
    assert outcome.attempts == HARD_MAX_ATTEMPTS
    assert len(harness.send_calls) == HARD_MAX_ATTEMPTS
    assert "qq.send.failed" in audit.events()
    failed = next(entry for entry in audit.entries if entry.event == "qq.send.failed")
    assert failed.extra["attempts"] == "3"
    await client.aclose()


async def test_does_not_retry_on_4xx() -> None:
    audit = InMemoryAuditLog()
    harness = Harness()
    harness.send_statuses = [400]
    client = make_client(harness, audit)

    outcome = await client.send_group_message("告警")

    assert outcome.ok is False
    assert len(harness.send_calls) == 1
    assert "qq.send.failed" in audit.events()
    await client.aclose()


async def test_active_message_has_no_msg_id() -> None:
    audit = InMemoryAuditLog()
    harness = Harness()
    client = make_client(harness, audit)

    await client.send_group_message("主动通知")

    assert harness.body() == {"content": "主动通知", "msg_type": 0}
    send_entry = next(entry for entry in audit.entries if entry.event == "qq.send")
    assert send_entry.extra["passive"] == "0"
    await client.aclose()


async def test_passive_reply_carries_msg_id_and_seq() -> None:
    """指令回复走被动回复：带触发消息 msg_id + msg_seq，不消耗主动消息额度。"""
    audit = InMemoryAuditLog()
    harness = Harness()
    client = make_client(harness, audit)

    outcome = await client.send_group_message(
        "已暂停", reply_to_msg_id="msg-123", msg_seq=2
    )

    assert outcome.ok is True
    assert harness.body() == {
        "content": "已暂停",
        "msg_type": 0,
        "msg_id": "msg-123",
        "msg_seq": 2,
    }
    send_entry = next(entry for entry in audit.entries if entry.event == "qq.send")
    assert send_entry.extra["passive"] == "1"
    await client.aclose()


async def test_passive_reply_clamps_invalid_seq() -> None:
    audit = InMemoryAuditLog()
    harness = Harness()
    client = make_client(harness, audit)

    await client.send_group_message("ok", reply_to_msg_id="msg-1", msg_seq=0)

    assert harness.body()["msg_seq"] == 1
    await client.aclose()


async def test_401_refreshes_token_and_retries() -> None:
    audit = InMemoryAuditLog()
    harness = Harness()
    harness.send_statuses = [401, 200]
    client = make_client(harness, audit)

    outcome = await client.send_group_message("告警")

    assert outcome.ok is True
    assert outcome.attempts == 2
    assert harness.token_calls == 2
    assert harness.send_calls[1].headers["Authorization"] == "QQBot tok-2"
    await client.aclose()


async def test_network_errors_are_retried_then_reported() -> None:
    audit = InMemoryAuditLog()
    harness = Harness()
    harness.raise_on_send = httpx.ConnectError("boom")
    client = make_client(harness, audit)

    outcome = await client.send_group_message("告警")  # 不得抛异常

    assert outcome.ok is False
    assert outcome.attempts == 3
    assert "network" in (outcome.error or "")
    assert "qq.send.failed" in audit.events()
    await client.aclose()


async def test_token_failure_degrades_without_raising() -> None:
    audit = InMemoryAuditLog()
    harness = Harness()
    harness.token_status = 500
    client = make_client(harness, audit)

    outcome = await client.send_group_message("告警")

    assert outcome.ok is False
    assert harness.send_calls == []
    assert "token" in (outcome.error or "")
    assert "qq.send.failed" in audit.events()
    await client.aclose()


async def test_long_text_is_truncated() -> None:
    audit = InMemoryAuditLog()
    harness = Harness()
    client = make_client(harness, audit, text_limit=20)

    await client.send_group_message("一" * 100)

    content = harness.body()["content"]
    assert isinstance(content, str)
    assert len(content) <= 20
    assert content.endswith("…")
    await client.aclose()


async def test_empty_text_is_not_sent() -> None:
    audit = InMemoryAuditLog()
    harness = Harness()
    client = make_client(harness, audit)

    outcome = await client.send_group_message("   ")

    assert outcome.ok is False
    assert harness.send_calls == []
    assert "qq.send.failed" in audit.events()
    await client.aclose()


async def test_audit_never_contains_secret_or_token() -> None:
    audit = InMemoryAuditLog()
    harness = Harness()
    harness.send_statuses = [500]
    client = make_client(harness, audit)

    await client.send_group_message("告警")

    dumped = json.dumps([entry.to_dict() for entry in audit.entries], ensure_ascii=False)
    assert SECRET not in dumped
    assert "tok-1" not in dumped
    await client.aclose()
