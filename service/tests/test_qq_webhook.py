"""QQ webhook 接口测试：配置校验、白名单、指令执行、非目标群/未知事件忽略。"""

from __future__ import annotations

from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient

from config import ConfigError, Settings
from main import create_app
from tests.fakes import FakeLLM, RecordingQQBotClient
from xianyu.mock import MockXianyuChannel

GROUP = "group-1"


def qq_settings(settings_factory: Callable[..., Settings]) -> Settings:
    return settings_factory(
        qq_bot_appid="app-1",
        qq_bot_secret="sekret",
        qq_target_group_openid=GROUP,
        qq_admin_user_ids="admin-1, admin-2",
    )


def event_payload(
    text: str,
    *,
    member: str = "admin-1",
    group: str = GROUP,
    event_id: str = "evt-1",
    event_type: str = "GROUP_AT_MESSAGE_CREATE",
) -> dict[str, object]:
    return {
        "op": 0,
        "id": "outer-id",
        "t": event_type,
        "d": {
            "id": event_id,
            "content": text,
            "group_openid": group,
            "author": {"member_openid": member, "id": member},
        },
    }


def test_status_reports_unconfigured(
    settings_factory: Callable[..., Settings],
) -> None:
    app = create_app(
        settings=settings_factory(), channel=MockXianyuChannel(), llm=FakeLLM([])
    )

    with TestClient(app) as client:
        status = client.get("/api/qq/status").json()
        healthy = client.get("/healthz").json()

    assert status["configured"] is False
    assert status["commands_ready"] is False
    assert healthy["qq_configured"] is False


def test_webhook_rejects_when_unconfigured(
    settings_factory: Callable[..., Settings],
) -> None:
    app = create_app(
        settings=settings_factory(), channel=MockXianyuChannel(), llm=FakeLLM([])
    )

    with TestClient(app) as client:
        response = client.post("/api/qq/events", json=event_payload("/pause buyer-1"))

    assert response.status_code == 409


def test_partial_qq_config_fails_startup(
    settings_factory: Callable[..., Settings],
) -> None:
    settings = settings_factory(qq_bot_appid="app-1")  # 只填了 AppID
    app = create_app(settings=settings, channel=MockXianyuChannel(), llm=FakeLLM([]))

    with pytest.raises(ConfigError, match="QQ"), TestClient(app):
        pass


def test_ws_enabled_without_qq_config_fails_startup(
    settings_factory: Callable[..., Settings],
) -> None:
    settings = settings_factory(qq_ws_enabled=True)
    app = create_app(settings=settings, channel=MockXianyuChannel(), llm=FakeLLM([]))

    with pytest.raises(ConfigError, match="QQ_WS_ENABLED"), TestClient(app):
        pass


def test_ws_enabled_runs_and_shuts_down_cleanly(
    settings_factory: Callable[..., Settings],
) -> None:
    """QQ_WS_ENABLED=true 时启动应成功、状态可见，退出时后台任务能干净取消。"""
    settings = settings_factory(
        qq_bot_appid="app-1",
        qq_bot_secret="sekret",
        qq_target_group_openid=GROUP,
        qq_admin_user_ids="admin-1",
        qq_ws_enabled=True,
        qq_ws_url="ws://127.0.0.1:9/websocket",  # 不可达，只验证生命周期
        qq_token_url="http://127.0.0.1:9/token",
        qq_send_timeout_seconds=1.0,
    )
    app = create_app(
        settings=settings,
        channel=MockXianyuChannel(),
        llm=FakeLLM([]),
        qq_client=RecordingQQBotClient(),
    )

    with TestClient(app) as client:
        status = client.get("/api/qq/status").json()
        assert status["configured"] is True
        assert status["ws_enabled"] is True


def test_status_reports_configured(
    settings_factory: Callable[..., Settings],
) -> None:
    app = create_app(
        settings=qq_settings(settings_factory),
        channel=MockXianyuChannel(),
        llm=FakeLLM([]),
        qq_client=RecordingQQBotClient(),
    )

    with TestClient(app) as client:
        status = client.get("/api/qq/status").json()
        healthy = client.get("/healthz").json()

    assert status["configured"] is True
    assert status["group_configured"] is True
    assert status["admin_count"] == 2
    assert status["commands_ready"] is True
    assert status["api_base"].startswith("https://")
    assert healthy["qq_configured"] is True


def test_admin_pause_command_pauses_and_replies(
    settings_factory: Callable[..., Settings],
) -> None:
    channel = MockXianyuChannel()
    qq_client = RecordingQQBotClient()
    app = create_app(
        settings=qq_settings(settings_factory),
        channel=channel,
        llm=FakeLLM([]),
        qq_client=qq_client,
    )

    with TestClient(app) as client:
        response = client.post("/api/qq/events", json=event_payload("/pause buyer-1"))
        session = client.get("/api/sessions/buyer-1").json()

        assert response.status_code == 200
        body = response.json()
        assert body["handled"] is True
        assert body["replied"] is True
        assert session["state"] == "paused"
        assert any("已暂停" in text for text in qq_client.sent_texts)


def test_admin_resume_command_restores_session(
    settings_factory: Callable[..., Settings],
) -> None:
    qq_client = RecordingQQBotClient()
    app = create_app(
        settings=qq_settings(settings_factory),
        channel=MockXianyuChannel(),
        llm=FakeLLM([]),
        qq_client=qq_client,
    )

    with TestClient(app) as client:
        client.post("/api/sessions/buyer-1/pause", json={"actor": "desktop"})
        response = client.post("/api/qq/events", json=event_payload("resume buyer-1"))
        session = client.get("/api/sessions/buyer-1").json()

    assert response.json()["handled"] is True
    assert session["state"] == "auto"
    assert any("已恢复" in text for text in qq_client.sent_texts)


def test_non_admin_command_is_ignored(
    settings_factory: Callable[..., Settings],
) -> None:
    qq_client = RecordingQQBotClient()
    app = create_app(
        settings=qq_settings(settings_factory),
        channel=MockXianyuChannel(),
        llm=FakeLLM([]),
        qq_client=qq_client,
    )

    with TestClient(app) as client:
        response = client.post(
            "/api/qq/events", json=event_payload("pause buyer-1", member="stranger")
        )
        session = client.get("/api/sessions/buyer-1").json()

    body = response.json()
    assert body["handled"] is False
    assert body["reason"] == "not_admin"
    assert session["state"] == "auto"
    assert any("被拒绝" in text for text in qq_client.sent_texts)


def test_callback_validation_is_explicitly_unsupported(
    settings_factory: Callable[..., Settings],
) -> None:
    app = create_app(
        settings=qq_settings(settings_factory),
        channel=MockXianyuChannel(),
        llm=FakeLLM([]),
        qq_client=RecordingQQBotClient(),
    )

    with TestClient(app) as client:
        response = client.post(
            "/api/qq/events",
            json={"op": 13, "d": {"plain_token": "abc", "event_ts": "123"}},
        )

    assert response.status_code == 501
    assert "Ed25519" in response.json()["detail"]


def test_unsupported_event_is_ignored(
    settings_factory: Callable[..., Settings],
) -> None:
    app = create_app(
        settings=qq_settings(settings_factory),
        channel=MockXianyuChannel(),
        llm=FakeLLM([]),
        qq_client=RecordingQQBotClient(),
    )

    with TestClient(app) as client:
        response = client.post(
            "/api/qq/events",
            json=event_payload("pause buyer-1", event_type="C2C_MESSAGE_CREATE"),
        )

    assert response.status_code == 200
    assert response.json()["handled"] is False
    assert response.json()["reason"] == "unsupported_event"


def test_other_group_is_ignored(
    settings_factory: Callable[..., Settings],
) -> None:
    qq_client = RecordingQQBotClient()
    app = create_app(
        settings=qq_settings(settings_factory),
        channel=MockXianyuChannel(),
        llm=FakeLLM([]),
        qq_client=qq_client,
    )

    with TestClient(app) as client:
        response = client.post(
            "/api/qq/events", json=event_payload("/pause buyer-1", group="other-group")
        )
        session = client.get("/api/sessions/buyer-1").json()

    assert response.json()["handled"] is False
    assert response.json()["reason"] == "other_group"
    assert session["state"] == "auto"
    assert qq_client.sent_texts == []
