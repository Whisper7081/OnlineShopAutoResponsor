from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from config import Settings
from main import create_app
from tests.fakes import FakeLLM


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


def test_wecom_status_and_healthz_when_disabled(tmp_path: Path) -> None:
    app = create_app(settings=_settings(tmp_path), llm=FakeLLM("ok"))

    with TestClient(app) as client:
        health = client.get("/healthz")
        assert health.status_code == 200
        assert health.json()["wecom_configured"] is False

        status = client.get("/api/wecom/status")
        assert status.status_code == 200
        data = status.json()
        assert data["configured"] is False
        assert data["bot_configured"] is False
        assert data["webhook_configured"] is False
        assert data["callback_configured"] is False
        assert data["commands_ready"] is False
        assert data["transport"] == "disabled"


def test_wecom_status_and_healthz_when_webhook_only(tmp_path: Path) -> None:
    secret_url = "https://example.invalid/hook?key=super-secret-wecom-key"
    app = create_app(
        settings=_settings(tmp_path, wecom_webhook_url=secret_url),
        llm=FakeLLM("ok"),
    )

    with TestClient(app) as client:
        health = client.get("/healthz")
        assert health.status_code == 200
        assert health.json()["wecom_configured"] is True

        status = client.get("/api/wecom/status")
        assert status.status_code == 200
        body_text = status.text
        assert "super-secret-wecom-key" not in body_text
        data = status.json()
        assert data["configured"] is True
        assert data["webhook_configured"] is True
        assert data["bot_configured"] is False
        assert data["commands_ready"] is False
        assert data["transport"] == "webhook"


def test_wecom_status_when_callback_mode(tmp_path: Path) -> None:
    import base64

    key = base64.b64encode(b"abcdefghijklmnopqrstuvwxyz012345").decode("ascii").rstrip("=")
    app = create_app(
        settings=_settings(
            tmp_path,
            wecom_callback_token="tok-secret",
            wecom_callback_encoding_aes_key=key,
            wecom_target_chat_id="chat-1",
            wecom_admin_user_ids="admin-1",
            wecom_ws_enabled=False,
        ),
        llm=FakeLLM("ok"),
    )
    with TestClient(app) as client:
        status = client.get("/api/wecom/status")
        assert status.status_code == 200
        assert "tok-secret" not in status.text
        data = status.json()
        assert data["configured"] is True
        assert data["callback_configured"] is True
        assert data["commands_ready"] is True
        assert data["transport"] == "callback"
