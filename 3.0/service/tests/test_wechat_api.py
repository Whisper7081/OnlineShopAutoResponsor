from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import main as main_module
from config import Settings
from main import create_app
from tests.fakes import FakeLLM
from wechat.bridge import WechatBridgeStatus, WechatLogoutResult, WechatSendResult
from wechat.notify import WechatNotifier
from wechat.runtime import WechatRuntime
from wechat.targets import WechatTarget, WechatTargetKind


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
    }
    values.update(overrides)
    return Settings(**values)


class FakeBridge:
    def __init__(self) -> None:
        self.sent: list[tuple[WechatTarget, str, str | None]] = []
        self.closed = False
        self.status_result = WechatBridgeStatus(ok=True, logged_in=True, ready=True)
        self.logout_result = WechatLogoutResult(ok=True)
        self.logouts = 0

    async def send(
        self, target: WechatTarget, text: str, *, request_id: str | None = None
    ) -> WechatSendResult:
        self.sent.append((target, text, request_id))
        return WechatSendResult(
            ok=True, attempts=1, request_id=request_id or "x", deduplicated=False
        )

    async def status(self) -> WechatBridgeStatus:
        return self.status_result

    async def logout(self) -> WechatLogoutResult:
        self.logouts += 1
        return self.logout_result

    async def aclose(self) -> None:
        self.closed = True


def test_wechat_status_is_disabled_by_default(tmp_path: Path) -> None:
    app = create_app(settings=_settings(tmp_path), llm=FakeLLM("ok"))
    with TestClient(app) as client:
        health = client.get("/healthz").json()
        assert health["wechat_configured"] is False
        status = client.get("/api/wechat/status")
        assert status.status_code == 200
        assert status.json() == {
            "configured": False,
            "notify_target_count": 0,
            "logged_in": False,
            "ready": False,
            "last_error": None,
            "commands_ready": False,
            "admin_count": 0,
        }


def test_wechat_status_and_escalation_pipeline_deliver_to_personal_wechat(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bridge = FakeBridge()
    target = WechatTarget(kind=WechatTargetKind.ROOM, target="运营群-secret")
    audits: list[object] = []

    def fake_build(
        settings: Settings, *, audit: object, **kwargs: object
    ) -> WechatRuntime:
        audits.append(audit)
        notifier = WechatNotifier(
            client=bridge,
            targets=(target,),
            audit=audit,  # type: ignore[arg-type]
        )
        return WechatRuntime(client=bridge, notifier=notifier, targets=(target,))

    monkeypatch.setattr(main_module, "build_wechat_runtime", fake_build)
    app = create_app(
        settings=_settings(tmp_path),
        llm=FakeLLM(["保证明天发货，绝对没问题。"]),
    )
    with TestClient(app) as client:
        status = client.get("/api/wechat/status")
        assert status.status_code == 200
        assert status.json()["configured"] is True
        assert status.json()["notify_target_count"] == 1
        assert status.json()["logged_in"] is True
        assert status.json()["ready"] is True

        response = client.post(
            "/api/simulate/inbound",
            json={
                "msg_id": "m-wechat-1",
                "buyer_id": "buyer-wechat-1",
                "text": "能便宜点吗",
            },
        )
        assert response.status_code == 200
        assert response.json()["status"] == "escalated"

        assert len(bridge.sent) == 1
        sent_target, sent_text, request_id = bridge.sent[0]
        assert sent_target == target
        assert request_id
        assert "【个人微信·捞人】" in sent_text
        assert "buyer-wechat-1" in sent_text

        entries = client.get("/api/audit?limit=50").json()["entries"]
        notify_entries = [
            entry for entry in entries if entry["event"].startswith("wechat.notify")
        ]
        assert len(notify_entries) == 1
        assert notify_entries[0]["event"] == "wechat.notify"
        assert notify_entries[0]["result"] == "ok"
        assert "运营群-secret" not in str(notify_entries)
        assert "能便宜点吗" not in notify_entries[0]["summary"]


def test_wechat_logout_endpoint_audits_and_reports_bridge_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bridge = FakeBridge()
    target = WechatTarget(kind=WechatTargetKind.ROOM, target="运营群-secret")

    def fake_build(
        settings: Settings, *, audit: object, **kwargs: object
    ) -> WechatRuntime:
        notifier = WechatNotifier(
            client=bridge,
            targets=(target,),
            audit=audit,  # type: ignore[arg-type]
        )
        return WechatRuntime(client=bridge, notifier=notifier, targets=(target,))

    monkeypatch.setattr(main_module, "build_wechat_runtime", fake_build)
    app = create_app(settings=_settings(tmp_path), llm=FakeLLM("ok"))
    with TestClient(app) as client:
        response = client.post("/api/wechat/logout")
        assert response.status_code == 200
        assert response.json() == {"ok": True}
        assert bridge.logouts == 1
        entries = client.get("/api/audit?event=wechat.logout").json()["entries"]
        assert entries and entries[0]["result"] == "ok"
        assert "运营群-secret" not in str(entries)

        bridge.logout_result = WechatLogoutResult(ok=False, error="http_502")
        failed = client.post("/api/wechat/logout")
        assert failed.status_code == 502
        entries = client.get("/api/audit?event=wechat.logout").json()["entries"]
        assert entries[0]["result"] == "failed"


def test_wechat_logout_is_conflict_when_not_configured(tmp_path: Path) -> None:
    app = create_app(settings=_settings(tmp_path), llm=FakeLLM("ok"))
    with TestClient(app) as client:
        response = client.post("/api/wechat/logout")
    assert response.status_code == 409
