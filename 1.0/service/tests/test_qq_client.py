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
        # 图片：GET 下载 + POST files 上传
        self.image_calls: list[httpx.Request] = []
        self.file_calls: list[httpx.Request] = []
        self.image_status = 200
        self.image_content_type = "image/png"
        self.image_bytes = b"\x89PNG\r\n\x1a\n" + b"0" * 64
        self.file_statuses: list[int] = [200]
        self.file_info = "fi-1"

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/app/getAppAccessToken":
            self.token_calls += 1
            if self.token_status != 200:
                return httpx.Response(self.token_status, json={"code": 1, "message": "bad"})
            return httpx.Response(
                200,
                json={"access_token": f"tok-{self.token_calls}", "expires_in": "7200"},
            )
        if request.method == "GET":
            self.image_calls.append(request)
            if self.image_status != 200:
                return httpx.Response(self.image_status, text="nope")
            return httpx.Response(
                200, content=self.image_bytes, headers={"content-type": self.image_content_type}
            )
        if request.url.path.endswith("/files"):
            self.file_calls.append(request)
            status = (
                self.file_statuses.pop(0)
                if len(self.file_statuses) > 1
                else self.file_statuses[0]
            )
            if 200 <= status < 300:
                return httpx.Response(
                    200, json={"file_info": self.file_info, "file_uuid": "u-1", "ttl": 0}
                )
            return httpx.Response(status, json={"code": 40001, "message": "nope"})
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


# ------------------------------------------------------------------ 图片消息
async def test_send_group_image_uploads_then_sends_media() -> None:
    audit = InMemoryAuditLog()
    harness = Harness()
    client = make_client(harness, audit)

    outcome = await client.send_group_image("https://img.example/a.png")

    assert outcome.ok is True
    assert outcome.attempts == 1
    assert len(harness.image_calls) == 1
    assert str(harness.image_calls[0].url) == "https://img.example/a.png"
    # 上传：multipart 带 file_image + file_type=1 + srv_send_msg=false
    upload = harness.file_calls[0]
    assert str(upload.url) == f"{API_BASE}/v2/groups/{GROUP}/files"
    assert upload.headers["Authorization"] == "QQBot tok-1"
    upload_body = upload.content.decode("utf-8", errors="ignore")
    assert 'name="file_type"' in upload_body and "1" in upload_body
    assert 'name="srv_send_msg"' in upload_body and "false" in upload_body
    assert 'name="file_image"' in upload_body
    # 发送：msg_type=7 + media.file_info
    assert harness.body() == {
        "content": "",
        "msg_type": 7,
        "media": {"file_info": "fi-1"},
    }
    entry = next(item for item in audit.entries if item.event == "qq.send.image")
    assert entry.extra["passive"] == "0"
    assert entry.extra["content_type"] == "image/png"
    assert entry.extra["bytes"] == str(len(harness.image_bytes))
    await client.aclose()


async def test_send_group_image_supports_passive_reply() -> None:
    audit = InMemoryAuditLog()
    harness = Harness()
    client = make_client(harness, audit)

    outcome = await client.send_group_image(
        "https://img.example/a.png", reply_to_msg_id="msg-9", msg_seq=2
    )

    assert outcome.ok is True
    assert harness.body() == {
        "content": "",
        "msg_type": 7,
        "media": {"file_info": "fi-1"},
        "msg_id": "msg-9",
        "msg_seq": 2,
    }
    entry = next(item for item in audit.entries if item.event == "qq.send.image")
    assert entry.extra["passive"] == "1"
    await client.aclose()


async def test_send_group_image_rejects_non_image_content_type() -> None:
    audit = InMemoryAuditLog()
    harness = Harness()
    harness.image_content_type = "application/pdf"
    client = make_client(harness, audit)

    outcome = await client.send_group_image("https://img.example/doc.pdf")

    assert outcome.ok is False
    assert outcome.attempts == 0
    assert harness.file_calls == []
    assert "不支持的图片类型" in (outcome.error or "")
    failed = next(item for item in audit.entries if item.event == "qq.send.failed")
    assert failed.extra["kind"] == "image"
    await client.aclose()


async def test_send_group_image_sends_original_bytes_without_size_limit() -> None:
    """图片不限制大小：大图也原样上传（超过平台上限时由平台报错）。"""
    audit = InMemoryAuditLog()
    harness = Harness()
    harness.image_bytes = b"x" * (8 * 1024 * 1024)  # 8MB，超过旧的 5MB 本地限制
    client = make_client(harness, audit)

    outcome = await client.send_group_image("https://img.example/big.png")

    assert outcome.ok is True
    assert len(harness.file_calls) == 1
    # 上传的 multipart 体积应包含原始图片字节（不做压缩/重编码）
    assert len(harness.file_calls[0].content) >= len(harness.image_bytes)
    entry = next(item for item in audit.entries if item.event == "qq.send.image")
    assert entry.extra["bytes"] == str(len(harness.image_bytes))
    await client.aclose()


async def test_send_group_image_fails_when_download_fails() -> None:
    audit = InMemoryAuditLog()
    harness = Harness()
    harness.image_status = 404
    client = make_client(harness, audit)

    outcome = await client.send_group_image("https://img.example/missing.png")

    assert outcome.ok is False
    assert harness.file_calls == []
    assert "下载失败" in (outcome.error or "")
    await client.aclose()


async def test_send_group_image_retries_upload_on_5xx() -> None:
    audit = InMemoryAuditLog()
    harness = Harness()
    harness.file_statuses = [500, 200]
    client = make_client(harness, audit)

    outcome = await client.send_group_image("https://img.example/a.png")

    assert outcome.ok is True
    assert outcome.attempts == 2
    assert len(harness.file_calls) == 2
    assert audit.events().count("qq.send.retry") == 1
    await client.aclose()


async def test_send_group_image_401_refreshes_token() -> None:
    audit = InMemoryAuditLog()
    harness = Harness()
    harness.file_statuses = [401, 200]
    client = make_client(harness, audit)

    outcome = await client.send_group_image("https://img.example/a.png")

    assert outcome.ok is True
    assert outcome.attempts == 2
    assert harness.token_calls == 2
    await client.aclose()


async def test_send_group_image_missing_file_info_fails() -> None:
    audit = InMemoryAuditLog()
    harness = Harness()
    harness.file_info = ""
    client = make_client(harness, audit)

    outcome = await client.send_group_image("https://img.example/a.png")

    assert outcome.ok is False
    assert "file_info" in (outcome.error or "")
    assert harness.send_calls == []
    await client.aclose()


