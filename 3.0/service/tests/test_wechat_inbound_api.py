from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from config import Settings
from main import create_app
from tests.fakes import FakeLLM
from xianyu.mock import MockXianyuChannel

BRIDGE_TOKEN = "bridge-test-token"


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
        "learning_data_dir": tmp_path / "learning",
        "humanlike_typing_enabled": False,
        "wechat_bridge_url": "http://bridge.invalid",
        "wechat_notify_targets": "room:运营群,contact:老板",
        "wechat_admin_user_ids": "admin-1",
        "wechat_bridge_token": BRIDGE_TOKEN,
    }
    values.update(overrides)
    return Settings(**values)


def _event(**overrides: object) -> dict[str, object]:
    values: dict[str, object] = {
        "event_id": "evt-1",
        "conversation_kind": "room",
        "conversation_id": "room-id",
        "conversation_name": "运营群",
        "sender_id": "admin-1",
        "text": "/pause buyer-wx-1",
        "msg_type": "text",
    }
    values.update(overrides)
    return values


def test_wechat_events_require_token_and_update_session_via_shared_dispatcher(
    tmp_path: Path,
) -> None:
    app = create_app(settings=_settings(tmp_path), llm=FakeLLM("ok"))
    headers = {"Authorization": f"Bearer {BRIDGE_TOKEN}"}

    with TestClient(app) as client:
        missing_auth = client.post("/api/wechat/events", json=_event())
        assert missing_auth.status_code == 401

        bad_auth = client.post(
            "/api/wechat/events",
            json=_event(),
            headers={"Authorization": "Bearer wrong-token"},
        )
        assert bad_auth.status_code == 401

        paused = client.post("/api/wechat/events", json=_event(), headers=headers)
        assert paused.status_code == 200
        assert paused.json()["handled"] is True
        assert paused.json()["reply"] and "buyer-wx-1" in paused.json()["reply"]
        session = client.get("/api/sessions/buyer-wx-1").json()
        assert session["state"] == "paused"
        assert session["pause_reason"] == "wechat_command"

        resumed = client.post(
            "/api/wechat/events",
            json=_event(event_id="evt-2", text="/resume buyer-wx-1"),
            headers=headers,
        )
        assert resumed.status_code == 200
        assert resumed.json()["handled"] is True
        assert client.get("/api/sessions/buyer-wx-1").json()["state"] == "auto"

        denied = client.post(
            "/api/wechat/events",
            json=_event(
                event_id="evt-3",
                sender_id="not-admin",
                text="/pause buyer-wx-denied",
            ),
            headers=headers,
        )
        assert denied.status_code == 200
        assert denied.json()["handled"] is False
        assert denied.json()["reason"] == "not_admin"

        ignored = client.post(
            "/api/wechat/events",
            json=_event(
                event_id="evt-4",
                conversation_id="other-room",
                conversation_name="其他群",
            ),
            headers=headers,
        )
        assert ignored.status_code == 200
        assert ignored.json()["handled"] is False
        assert ignored.json()["reason"] == "other_conversation"

        entries = client.get("/api/audit?limit=50").json()["entries"]
        events = [entry["event"] for entry in entries]
        assert "wechat.event.denied" in events
        assert "wechat.command" in events
        assert "wechat.event.ignored" in events


def test_wechat_events_disabled_when_not_configured(tmp_path: Path) -> None:
    app = create_app(
        settings=_settings(
            tmp_path,
            wechat_bridge_url="",
            wechat_notify_targets="",
            wechat_admin_user_ids="",
            wechat_bridge_token="",
        ),
        llm=FakeLLM("ok"),
    )
    with TestClient(app) as client:
        response = client.post("/api/wechat/events", json=_event())

    assert response.status_code == 409


def test_wechat_reply_command_sends_to_xianyu_and_pauses_session(tmp_path: Path) -> None:
    channel = MockXianyuChannel()
    app = create_app(
        settings=_settings(tmp_path),
        channel=channel,
        llm=FakeLLM("ok"),
    )
    headers = {"Authorization": f"Bearer {BRIDGE_TOKEN}"}
    with TestClient(app) as client:
        response = client.post(
            "/api/wechat/events",
            headers=headers,
            json=_event(
                event_id="evt-reply",
                text="/reply buyer-wx-reply 您好，马上处理",
            ),
        )
        assert response.status_code == 200
        assert response.json()["handled"] is True
        assert channel.sent == [("buyer-wx-reply", "您好，马上处理")]
        session = client.get("/api/sessions/buyer-wx-reply").json()
        assert session["state"] == "paused"
        assert session["pause_reason"] == "wechat_human_reply"
