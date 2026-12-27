"""本地 HTTP API 鉴权：token、Host/Origin、启动期校验与公开路径。"""

from __future__ import annotations

from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient

from config import ConfigError, Settings
from main import create_app
from tests.conftest import TEST_API_TOKEN
from tests.fakes import FakeLLM
from xianyu.mock import MockXianyuChannel


def _auth_app(settings_factory: Callable[..., Settings]):
    settings = settings_factory(local_api_auth_enabled=True, local_api_token=TEST_API_TOKEN)
    return create_app(
        settings=settings,
        channel=MockXianyuChannel(),
        llm=FakeLLM(["好的，收到"]),
    )


def test_api_requires_token_but_healthz_is_public(settings_factory) -> None:
    app = _auth_app(settings_factory)
    with TestClient(app, base_url="http://127.0.0.1:10086") as client:
        assert client.get("/healthz").status_code == 200
        assert client.get("/api/sessions").status_code == 401

        wrong = client.get("/api/sessions", headers={"X-API-Token": "wrong-token"})
        assert wrong.status_code == 401

        via_header = client.get("/api/sessions", headers={"X-API-Token": TEST_API_TOKEN})
        assert via_header.status_code == 200

        via_bearer = client.get(
            "/api/sessions", headers={"Authorization": f"Bearer {TEST_API_TOKEN}"}
        )
        assert via_bearer.status_code == 200

        assert client.get("/docs").status_code == 200


def test_api_rejects_foreign_host_and_origin(settings_factory) -> None:
    app = _auth_app(settings_factory)
    with TestClient(app, base_url="http://127.0.0.1:10086") as client:
        bad_host = client.get(
            "/api/sessions",
            headers={"Host": "evil.example", "X-API-Token": TEST_API_TOKEN},
        )
        assert bad_host.status_code == 400

        bad_origin = client.get(
            "/api/sessions",
            headers={"Origin": "https://evil.example", "X-API-Token": TEST_API_TOKEN},
        )
        assert bad_origin.status_code == 403

        desktop_origin = client.get(
            "/api/sessions",
            headers={"Origin": "app://desktop", "X-API-Token": TEST_API_TOKEN},
        )
        assert desktop_origin.status_code == 200

        local_dev_origin = client.get(
            "/api/sessions",
            headers={"Origin": "http://127.0.0.1:5173", "X-API-Token": TEST_API_TOKEN},
        )
        assert local_dev_origin.status_code == 200


def test_startup_fails_when_auth_enabled_without_token(settings_factory) -> None:
    settings = settings_factory(local_api_auth_enabled=True, local_api_token="")
    with pytest.raises(ConfigError, match="LOCAL_API_TOKEN"):
        create_app(settings=settings, channel=MockXianyuChannel(), llm=FakeLLM([]))


def test_auth_disabled_allows_local_api(settings_factory) -> None:
    settings = settings_factory(local_api_auth_enabled=False)
    app = create_app(settings=settings, channel=MockXianyuChannel(), llm=FakeLLM([]))
    with TestClient(app, base_url="http://127.0.0.1:10086") as client:
        assert client.get("/api/sessions").status_code == 200
