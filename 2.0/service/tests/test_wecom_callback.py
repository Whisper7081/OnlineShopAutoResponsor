from __future__ import annotations

import base64
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from config import Settings
from main import create_app
from tests.fakes import FakeLLM
from wecom.crypto import WecomCallbackCrypto

TEST_ENCODING_KEY = (
    base64.b64encode(b"abcdefghijklmnopqrstuvwxyz012345").decode("ascii").rstrip("=")
)
TEST_TOKEN = "wecom-callback-token"


def _settings(tmp_path: Path, **overrides: object) -> Settings:
    values: dict[str, object] = {
        "_env_file": None,
        "llm_api_key": "test-key",
        "llm_base_url": "http://llm.invalid/v1",
        "llm_model": "test-model",
        "session_backend": "memory",
        "xianyu_backend": "mock",
        "audit_log_path": tmp_path / "audit.jsonl",
        "learning_enabled": False,
        "humanlike_typing_enabled": False,
    }
    values.update(overrides)
    return Settings(**values)


def test_callback_crypto_roundtrip_and_receive_id_check() -> None:
    crypto = WecomCallbackCrypto(
        token=TEST_TOKEN, encoding_aes_key=TEST_ENCODING_KEY, receive_id="bot-1"
    )
    packet = crypto.encrypt('{"hello":"世界"}', timestamp="1700000000", nonce="n1")
    assert crypto.verify("1700000000", "n1", packet["encrypt"], packet["msgsignature"]) is True
    assert crypto.verify("1700000000", "n1", packet["encrypt"], "bad-sig") is False
    assert crypto.decrypt(packet["encrypt"]) == '{"hello":"世界"}'

    other = WecomCallbackCrypto(
        token=TEST_TOKEN, encoding_aes_key=TEST_ENCODING_KEY, receive_id="bot-2"
    )
    with pytest.raises(ValueError, match="receive_id"):
        other.decrypt(packet["encrypt"])


def test_wecom_callback_endpoints_when_unconfigured(tmp_path: Path) -> None:
    app = create_app(settings=_settings(tmp_path), llm=FakeLLM("ok"))
    with TestClient(app) as client:
        assert client.get("/api/wecom/events").status_code == 409
        assert client.post("/api/wecom/events", json={}).status_code == 409


def test_wecom_callback_get_verify_and_bad_signature(tmp_path: Path) -> None:
    crypto = WecomCallbackCrypto(
        token=TEST_TOKEN, encoding_aes_key=TEST_ENCODING_KEY, receive_id="bot-1"
    )
    app = create_app(
        settings=_settings(
            tmp_path,
            wecom_callback_token=TEST_TOKEN,
            wecom_callback_encoding_aes_key=TEST_ENCODING_KEY,
            wecom_callback_receive_id="bot-1",
            wecom_target_chat_id="chat-1",
            wecom_admin_user_ids="admin-1",
            wecom_ws_enabled=False,
        ),
        llm=FakeLLM("ok"),
    )
    packet = crypto.encrypt("echo-ok", timestamp="1700000001", nonce="abc")

    with TestClient(app) as client:
        bad = client.get(
            "/api/wecom/events",
            params={
                "msg_signature": "bad",
                "timestamp": "1700000001",
                "nonce": "abc",
                "echostr": packet["encrypt"],
            },
        )
        assert bad.status_code == 401

        ok = client.get(
            "/api/wecom/events",
            params={
                "msg_signature": packet["msgsignature"],
                "timestamp": "1700000001",
                "nonce": "abc",
                "echostr": packet["encrypt"],
            },
        )
        assert ok.status_code == 200
        assert ok.text == "echo-ok"

        audit_events = [
            item["event"] for item in client.get("/api/audit?limit=20").json()["entries"]
        ]
        assert "wecom.webhook.signature_denied" in audit_events
        assert "wecom.webhook.validation" in audit_events


def test_wecom_callback_post_executes_command_and_returns_encrypted_reply(tmp_path: Path) -> None:
    crypto = WecomCallbackCrypto(
        token=TEST_TOKEN, encoding_aes_key=TEST_ENCODING_KEY, receive_id="bot-1"
    )
    app = create_app(
        settings=_settings(
            tmp_path,
            wecom_callback_token=TEST_TOKEN,
            wecom_callback_encoding_aes_key=TEST_ENCODING_KEY,
            wecom_callback_receive_id="bot-1",
            wecom_target_chat_id="chat-1",
            wecom_admin_user_ids="admin-1",
            wecom_ws_enabled=False,
        ),
        llm=FakeLLM("ok"),
    )
    inbound = json.dumps(
        {
            "msgid": "cb-msg-1",
            "aibotid": "bot-1",
            "chatid": "chat-1",
            "chattype": "group",
            "from": {"userid": "admin-1"},
            "msgtype": "text",
            "text": {"content": "/pause buyer-cb"},
        },
        ensure_ascii=False,
    )
    packet = crypto.encrypt(inbound, timestamp="1700000002", nonce="xyz")

    with TestClient(app) as client:
        resp = client.post(
            "/api/wecom/events",
            params={
                "msg_signature": packet["msgsignature"],
                "timestamp": "1700000002",
                "nonce": "xyz",
            },
            json={"encrypt": packet["encrypt"]},
        )
        assert resp.status_code == 200
        reply_packet = resp.json()
        decrypted = json.loads(crypto.decrypt(reply_packet["encrypt"]))
        assert decrypted["msgtype"] == "stream"
        assert decrypted["stream"]["finish"] is True
        assert "buyer-cb" in decrypted["stream"]["content"]

        session = client.get("/api/sessions/buyer-cb").json()
        assert session["state"] == "paused"
        assert session["pause_reason"] == "wecom_command"

        other_group = json.dumps(
            {
                "msgid": "cb-msg-2",
                "chatid": "other-chat",
                "chattype": "group",
                "from": {"userid": "admin-1"},
                "msgtype": "text",
                "text": {"content": "/pause buyer-other"},
            }
        )
        other_packet = crypto.encrypt(other_group, timestamp="1700000003", nonce="xyz")
        ignored = client.post(
            "/api/wecom/events",
            params={
                "msg_signature": other_packet["msgsignature"],
                "timestamp": "1700000003",
                "nonce": "xyz",
            },
            json={"encrypt": other_packet["encrypt"]},
        )
        assert ignored.status_code == 200
        assert ignored.json() == {"errcode": 0, "errmsg": "ok"}
