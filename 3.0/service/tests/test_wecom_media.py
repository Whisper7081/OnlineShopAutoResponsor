from __future__ import annotations

import base64
import hashlib
import json

import httpx
import pytest

from core.audit import InMemoryAuditLog
from core.notify import CustomizationNotice
from wecom.client import WecomClient
from wecom.events import parse_message
from wecom.media import (
    MAX_UPLOAD_CHUNK_BYTES,
    MAX_UPLOAD_CHUNKS,
    MAX_WEBHOOK_IMAGE_BYTES,
    build_webhook_image_payload,
    decrypt_media_bytes,
    download_media,
    encrypt_media_bytes,
    split_upload_chunks,
)
from wecom.notify import WecomBotNotifier, WecomWebhookNotifier

TEST_AES_KEY = base64.b64encode(b"0123456789abcdef0123456789abcdef").decode("ascii").rstrip("=")


def test_media_encrypt_decrypt_roundtrip_and_errors() -> None:
    plaintext = b"hello wecom media bytes" * 5
    encrypted = encrypt_media_bytes(plaintext, TEST_AES_KEY)

    assert decrypt_media_bytes(encrypted, TEST_AES_KEY) == plaintext

    with pytest.raises(ValueError, match="32 字节"):
        decrypt_media_bytes(encrypted, base64.b64encode(b"short").decode("ascii"))

    tampered = encrypted[:-1] + bytes([encrypted[-1] ^ 0xFF])
    with pytest.raises(ValueError, match="填充"):
        decrypt_media_bytes(tampered, TEST_AES_KEY)


def test_build_webhook_image_payload_and_limit() -> None:
    raw = b"\x89PNG\r\n\x1a\nfake"
    payload = build_webhook_image_payload(raw)
    assert payload == {
        "msgtype": "image",
        "image": {
            "base64": base64.b64encode(raw).decode("ascii"),
            "md5": hashlib.md5(raw).hexdigest(),
        },
    }

    with pytest.raises(ValueError, match="空"):
        build_webhook_image_payload(b"")
    with pytest.raises(ValueError, match="上限"):
        build_webhook_image_payload(b"x" * (MAX_WEBHOOK_IMAGE_BYTES + 1))


def test_split_upload_chunks_and_limits() -> None:
    chunks = split_upload_chunks(b"a" * (MAX_UPLOAD_CHUNK_BYTES + 10))
    assert len(chunks) == 2
    assert len(chunks[0]) == MAX_UPLOAD_CHUNK_BYTES
    assert len(chunks[1]) == 10

    with pytest.raises(ValueError, match="空"):
        split_upload_chunks(b"")
    with pytest.raises(ValueError, match="上限"):
        split_upload_chunks(b"x" * (MAX_UPLOAD_CHUNKS + 1), chunk_size=1)


class FakeMediaGateway:
    def __init__(self, responses: list[dict[str, object]]) -> None:
        self.responses = list(responses)
        self.sent: list[dict[str, object]] = []

    async def request(self, payload: str, *, req_id: str) -> dict[str, object]:
        self.sent.append(json.loads(payload))
        return self.responses.pop(0)


@pytest.mark.asyncio
async def test_client_upload_media_and_send_image_file() -> None:
    gateway = FakeMediaGateway(
        [
            {"errcode": 0, "body": {"upload_id": "up-1"}},
            {"errcode": 0},
            {"errcode": 0, "body": {"media_id": "media-123"}},
            {"errcode": 0},
            {"errcode": 0},
        ]
    )
    audit = InMemoryAuditLog()
    client = WecomClient(gateway=gateway, audit=audit)  # type: ignore[arg-type]

    media_id = await client.upload_media(b"img-bytes", media_type="image", filename="a.png")
    assert media_id == "media-123"
    assert [frame["cmd"] for frame in gateway.sent] == [
        "aibot_upload_media_init",
        "aibot_upload_media_chunk",
        "aibot_upload_media_finish",
    ]
    assert "wecom.media.upload" in audit.events()

    img_out = await client.send_image("chat-1", "media-123")
    file_out = await client.send_file("chat-1", "media-123")
    assert img_out.ok is True
    assert file_out.ok is True
    assert "wecom.send.image" in audit.events()
    assert "wecom.send.file" in audit.events()


@pytest.mark.asyncio
async def test_client_upload_media_failure_audits_and_returns_none() -> None:
    gateway = FakeMediaGateway([{"errcode": 40014}])
    audit = InMemoryAuditLog()
    client = WecomClient(gateway=gateway, audit=audit)  # type: ignore[arg-type]

    assert await client.upload_media(b"img-bytes") is None
    assert "wecom.media.failed" in audit.events()


@pytest.mark.asyncio
async def test_webhook_notifier_sends_customization_image_and_isolates_failure() -> None:
    posted: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET" and "ok.png" in str(request.url):
            return httpx.Response(200, content=b"png-data", headers={"content-type": "image/png"})
        if request.method == "GET" and "bad.png" in str(request.url):
            return httpx.Response(404)
        posted.append(json.loads(request.content))
        return httpx.Response(200, json={"errcode": 0})

    audit = InMemoryAuditLog()
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        notifier = WecomWebhookNotifier(
            webhook_url="https://example.invalid/hook?key=secret-hook",
            audit=audit,
            http=http,
        )
        ok = await notifier.send_customization(
            CustomizationNotice(
                buyer_id="b1",
                buyer_nick="买家",
                text="请看图",
                image_urls=("https://img.invalid/ok.png", "https://img.invalid/bad.png"),
            )
        )

    assert ok is True
    assert posted[0]["msgtype"] == "markdown"
    assert posted[1]["msgtype"] == "image"
    assert "wecom.notify" in audit.events()
    assert "wecom.notify.image" in audit.events()
    assert "wecom.notify.failed" in audit.events()
    assert all("secret-hook" not in entry.summary for entry in audit.read_all())


@pytest.mark.asyncio
async def test_bot_notifier_sends_customization_image() -> None:
    gateway = FakeMediaGateway(
        [
            {"errcode": 0},  # send_markdown
            {"errcode": 0, "body": {"upload_id": "up-1"}},
            {"errcode": 0},
            {"errcode": 0, "body": {"media_id": "med-9"}},
            {"errcode": 0},  # send_image
        ]
    )
    audit = InMemoryAuditLog()
    client = WecomClient(gateway=gateway, audit=audit)  # type: ignore[arg-type]

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"jpeg-bytes", headers={"content-type": "image/jpeg"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        notifier = WecomBotNotifier(
            client=client, target_chat_id="chat-1", audit=audit, http=http
        )
        ok = await notifier.send_customization(
            CustomizationNotice(
                buyer_id="b1",
                buyer_nick="买家",
                text="定制图",
                image_urls=("https://img.invalid/a.jpg",),
            )
        )

    assert ok is True
    assert "wecom.notify.image" in audit.events()
    assert gateway.sent[-1]["body"]["msgtype"] == "image"  # type: ignore[index]


def test_parse_single_chat_media_and_mixed_image_attachments() -> None:
    single = parse_message(
        {
            "cmd": "aibot_msg_callback",
            "headers": {"req_id": "r1"},
            "body": {
                "msgid": "m1",
                "aibotid": "bot-1",
                "chattype": "single",
                "from": {"userid": "u1"},
                "msgtype": "image",
                "image": {"url": "https://img.invalid/enc.bin", "aeskey": TEST_AES_KEY},
            },
        },
        target_chat_id="chat-1",
        bot_id="bot-1",
        allow_single_chat=True,
    )
    assert single is not None
    assert single.is_group is False
    assert len(single.image_attachments) == 1
    assert single.image_attachments[0].aes_key == TEST_AES_KEY

    mixed = parse_message(
        {
            "cmd": "aibot_msg_callback",
            "headers": {"req_id": "r2"},
            "body": {
                "msgid": "m2",
                "aibotid": "bot-1",
                "chatid": "chat-1",
                "chattype": "group",
                "from": {"userid": "u1"},
                "msgtype": "mixed",
                "mixed": {
                    "msg_item": [
                        {"msgtype": "text", "text": {"content": "看下这个"}},
                        {"msgtype": "image", "image": {"url": "https://img.invalid/m.png"}},
                    ]
                },
            },
        },
        target_chat_id="chat-1",
        bot_id="bot-1",
    )
    assert mixed is not None
    assert mixed.text == "看下这个"
    assert [a.url for a in mixed.image_attachments] == ["https://img.invalid/m.png"]


@pytest.mark.asyncio
async def test_download_media_streaming_limits_and_decrypt() -> None:
    plaintext = b"stream-media-secret-payload"
    encrypted = encrypt_media_bytes(plaintext, TEST_AES_KEY)

    class ChunkedStream(httpx.AsyncByteStream):
        def __init__(self, chunks: list[bytes]) -> None:
            self._chunks = chunks
            self.yielded = 0

        async def __aiter__(self):  # type: ignore[no-untyped-def]
            for chunk in self._chunks:
                self.yielded += 1
                yield chunk

    oversized_stream = ChunkedStream([b"a" * 6, b"b" * 6, b"c" * 6])

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.endswith("/ok.bin"):
            return httpx.Response(
                200,
                content=encrypted,
                headers={"content-type": "image/png; charset=binary"},
            )
        if url.endswith("/empty.bin"):
            return httpx.Response(200, content=b"")
        if url.endswith("/header-big.bin"):
            return httpx.Response(200, content=b"x", headers={"content-length": "999"})
        if url.endswith("/stream-big.bin"):
            return httpx.Response(200, stream=oversized_stream)
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        data, content_type = await download_media(
            "https://img.invalid/ok.bin",
            http=http,
            max_bytes=1024,
            aes_key=TEST_AES_KEY,
        )
        assert data == plaintext
        assert content_type == "image/png"

        with pytest.raises(ValueError, match="空"):
            await download_media("https://img.invalid/empty.bin", http=http, max_bytes=100)

        with pytest.raises(ValueError, match="上限"):
            await download_media("https://img.invalid/header-big.bin", http=http, max_bytes=100)

        with pytest.raises(ValueError, match="上限"):
            await download_media("https://img.invalid/stream-big.bin", http=http, max_bytes=10)
        assert oversized_stream.yielded == 2
