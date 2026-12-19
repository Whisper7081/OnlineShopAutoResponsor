"""服务启动与 HTTP 接口测试：规则缺失必须启动失败、暂停/恢复、模拟入站。"""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from agent.rules import ReplyRulesError
from config import PROJECT_ROOT, SERVICE_DIR, ConfigError, Settings
from main import create_app
from tests.conftest import SAMPLE_RULES
from tests.fakes import FakeLLM
from xianyu.mock import MockXianyuChannel


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def test_blank_path_env_falls_back_to_defaults(tmp_path: Path) -> None:
    """`.env.example` 里留空的路径键（REPLY_RULES_PATH= / AUDIT_LOG_PATH=）必须回退默认值.

    回归：空串会解析成 `Path(".")`，按 README 快速开始跑服务会直接启动失败。
    """
    env_file = tmp_path / ".env"
    env_file.write_text("REPLY_RULES_PATH=\nAUDIT_LOG_PATH=\n", encoding="utf-8")

    settings = Settings(_env_file=env_file)

    assert settings.reply_rules_path == PROJECT_ROOT / "agent" / "reply-rules.md"
    assert settings.audit_log_path == SERVICE_DIR / "data" / "audit.jsonl"


def test_startup_fails_when_reply_rules_missing(
    settings_factory: Callable[..., Settings], tmp_path: Path
) -> None:
    """硬性规则：reply-rules.md 缺失时服务必须启动失败，绝不使用默认规则。"""
    settings = settings_factory(reply_rules_path=tmp_path / "does-not-exist.md")
    app = create_app(settings=settings, channel=MockXianyuChannel(), llm=FakeLLM([]))

    with pytest.raises(ReplyRulesError), TestClient(app):
        pass


def test_startup_fails_when_llm_key_missing(
    settings_factory: Callable[..., Settings]
) -> None:
    settings = settings_factory(llm_api_key="")
    app = create_app(settings=settings, channel=MockXianyuChannel(), llm=FakeLLM([]))

    with pytest.raises(ConfigError, match="LLM_API_KEY"), TestClient(app):
        pass


def test_healthz_reports_rules_sha(settings_factory: Callable[..., Settings]) -> None:
    settings = settings_factory()
    app = create_app(settings=settings, channel=MockXianyuChannel(), llm=FakeLLM([]))

    with TestClient(app) as client:
        response = client.get("/healthz")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["rules_sha256"] == _sha(SAMPLE_RULES)
    assert body["session_backend"] == "memory"


def test_simulate_inbound_replies_through_pipeline(
    settings_factory: Callable[..., Settings],
) -> None:
    settings = settings_factory()
    channel = MockXianyuChannel()
    app = create_app(settings=settings, channel=channel, llm=FakeLLM(["好的，这款支持定制。"]))

    with TestClient(app) as client:
        response = client.post(
            "/api/simulate/inbound",
            json={"msg_id": "sim-1", "buyer_id": "buyer-9", "text": "这款是头层牛皮吗"},
        )

    assert response.status_code == 200
    assert response.json()["status"] == "replied"
    assert channel.sent_texts == ["好的，这款支持定制。"]


def test_pause_then_resume_returns_history(
    settings_factory: Callable[..., Settings],
) -> None:
    settings = settings_factory()
    channel = MockXianyuChannel()
    app = create_app(settings=settings, channel=channel, llm=FakeLLM([]))

    with TestClient(app) as client:
        paused = client.post("/api/sessions/buyer-1/pause", json={"actor": "desktop"})
        assert paused.status_code == 200
        assert paused.json()["state"] == "paused"

        skipped = client.post(
            "/api/simulate/inbound",
            json={"msg_id": "sim-2", "buyer_id": "buyer-1", "text": "在吗"},
        )
        assert skipped.json()["status"] == "paused_skipped"

        resumed = client.post("/api/sessions/buyer-1/resume", json={"actor": "qq-admin"})
        assert resumed.status_code == 200
        body = resumed.json()
        assert body["state"] == "auto"
        assert any("在吗" in item for item in body["history"])

        again = client.post("/api/sessions/buyer-1/resume", json={"actor": "qq-admin"})
        assert again.status_code == 409


def test_get_session_view(settings_factory: Callable[..., Settings]) -> None:
    settings = settings_factory()
    app = create_app(settings=settings, channel=MockXianyuChannel(), llm=FakeLLM(["在的。"]))

    with TestClient(app) as client:
        client.post(
            "/api/simulate/inbound",
            json={"msg_id": "sim-3", "buyer_id": "buyer-2", "text": "你好"},
        )
        response = client.get("/api/sessions/buyer-2")

    assert response.status_code == 200
    body = response.json()
    assert body["state"] == "auto"
    assert body["messages"]
