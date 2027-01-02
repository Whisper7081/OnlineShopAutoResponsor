"""补齐的桌面端依赖接口：告警记录、商品详情、规则热重载、闲鱼登录/状态。"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from agent.llm import LLMError
from config import Settings
from main import create_app
from tests.conftest import SAMPLE_RULES
from tests.fakes import FakeLLM
from xianyu.credentials import XIANYU_COOKIE_SECRET, InMemorySecretStore
from xianyu.mock import MockXianyuChannel
from xianyu.protocol import ItemInfo

GOOD_COOKIE = "unb=12345678; _m_h5_tk=abcdef012345_1700000000000; cookie2=xyz"
RELOAD_MARKER = "新增规则标记 RELOAD_MARKER_9f"


def test_alerts_endpoint_derives_escalation(
    settings_factory: Callable[..., Settings],
) -> None:
    app = create_app(
        settings=settings_factory(),
        channel=MockXianyuChannel(),
        llm=FakeLLM([LLMError("上游挂了")]),
    )

    with TestClient(app) as client:
        client.post(
            "/api/simulate/inbound",
            json={"msg_id": "al-1", "buyer_id": "buyer-al", "text": "在吗"},
        )
        body = client.get("/api/alerts").json()

        assert body["count"] >= 1
        first = next(item for item in body["alerts"] if item["kind"] == "escalation")
        assert first["kind"] == "escalation"
        assert first["buyer_id"] == "buyer-al"
        assert first["msg_id"] == "al-1"
        assert "llm_error" in first["summary"]
        assert client.get("/api/alerts?kind=customization").json()["count"] == 0
        assert client.get("/api/alerts?kind=bogus").status_code == 422


def test_items_endpoint(settings_factory: Callable[..., Settings]) -> None:
    item = ItemInfo(
        item_id="item-1",
        title="手工钱包",
        description="头层牛皮，可定制刻字",
        price="168.00",
        condition="全新",
        attributes={"材质": "头层牛皮"},
        image_urls=("https://img.example/1.jpg",),
    )
    app = create_app(
        settings=settings_factory(),
        channel=MockXianyuChannel({"item-1": item}),
        llm=FakeLLM([]),
    )

    with TestClient(app) as client:
        ok = client.get("/api/items/item-1")
        assert ok.status_code == 200
        body = ok.json()
        assert body["item_id"] == "item-1"
        assert body["title"] == "手工钱包"
        assert body["attributes"] == {"材质": "头层牛皮"}
        assert body["image_urls"] == ["https://img.example/1.jpg"]
        assert client.get("/api/items/item-404").status_code == 404


def test_rules_reload_takes_effect(settings_factory: Callable[..., Settings]) -> None:
    settings = settings_factory()
    llm = FakeLLM(["好的。"])
    app = create_app(settings=settings, channel=MockXianyuChannel(), llm=llm)

    with TestClient(app) as client:
        before = client.get("/healthz").json()["rules_sha256"]
        rules_path: Path = settings.reply_rules_path
        rules_path.write_text(SAMPLE_RULES + f"\n## 新增\n- {RELOAD_MARKER}\n", encoding="utf-8")

        reloaded = client.post("/api/rules/reload")
        assert reloaded.status_code == 200
        body = reloaded.json()
        assert body["sha256"] != before
        assert body["path"].endswith("reply-rules.md")
        assert client.get("/healthz").json()["rules_sha256"] == body["sha256"]

        reply = client.post(
            "/api/simulate/inbound",
            json={"msg_id": "r-1", "buyer_id": "buyer-r", "text": "你好"},
        )
        assert reply.json()["status"] == "replied"
        system = llm.calls[-1][0]
        assert RELOAD_MARKER in system


def test_xianyu_login_then_status(settings_factory: Callable[..., Settings]) -> None:
    store = InMemorySecretStore()
    validator_calls: list[str] = []

    def validator(raw: str) -> str:
        validator_calls.append(raw)
        return "12345678"

    app = create_app(
        settings=settings_factory(),
        channel=MockXianyuChannel(),
        llm=FakeLLM([]),
        secret_store=store,
        xianyu_validator=validator,
    )

    with TestClient(app) as client:
        before = client.get("/api/xianyu/status").json()
        assert before["cookie_configured"] is False
        assert before["unb_masked"] is None
        assert before["auth_detail"]

        bad = client.post("/api/xianyu/login", json={"cookie": "not-a-cookie"})
        assert bad.status_code == 200
        assert bad.json()["ok"] is False
        assert "not-a-cookie" not in bad.text

        ok = client.post("/api/xianyu/login", json={"cookie": GOOD_COOKIE})
        assert ok.status_code == 200
        body = ok.json()
        assert body["ok"] is True
        assert body["unb_masked"] == "1234***"
        assert body["channel_reconnected"] is False
        assert GOOD_COOKIE not in ok.text
        assert "12345678" not in ok.text
        assert store.get(XIANYU_COOKIE_SECRET) is not None

        after = client.get("/api/xianyu/status").json()
        assert after["cookie_configured"] is True
        assert after["unb_masked"] == "1234***"
        assert after["saved_at"] is not None
        assert after["expires_at"] is not None
        assert validator_calls == [GOOD_COOKIE]

        out = client.post("/api/xianyu/logout")
        assert out.status_code == 200
        assert out.json()["ok"] is True
        cleared = client.get("/api/xianyu/status").json()
        assert cleared["cookie_configured"] is False
        assert store.get(XIANYU_COOKIE_SECRET) is None


def test_login_requires_non_empty_cookie(settings_factory: Callable[..., Settings]) -> None:
    app = create_app(
        settings=settings_factory(),
        channel=MockXianyuChannel(),
        llm=FakeLLM([]),
        secret_store=InMemorySecretStore(),
    )

    with TestClient(app) as client:
        response = client.post("/api/xianyu/login", json={"cookie": ""})

    assert response.status_code == 422


def test_alerts_include_system_flag(settings_factory: Callable[..., Settings]) -> None:
    app = create_app(
        settings=settings_factory(),
        channel=MockXianyuChannel(),
        llm=FakeLLM([]),
    )

    with TestClient(app) as client:
        assert client.get("/api/alerts?include_system=true").json()["count"] == 0
        assert client.get("/api/alerts").status_code == 200


@pytest.mark.parametrize("limit", [1, 500, 10_000])
def test_alerts_limit_edges(settings_factory: Callable[..., Settings], limit: int) -> None:
    app = create_app(
        settings=settings_factory(),
        channel=MockXianyuChannel(),
        llm=FakeLLM([]),
    )

    with TestClient(app) as client:
        assert client.get(f"/api/alerts?limit={limit}").status_code == 200


def test_sessions_search_and_rich_messages(
    settings_factory: Callable[..., Settings],
) -> None:
    channel = MockXianyuChannel()
    app = create_app(
        settings=settings_factory(),
        channel=channel,
        llm=FakeLLM(["好的，收到。"]),
    )
    with TestClient(app) as client:
        client.post(
            "/api/simulate/inbound",
            json={
                "msg_id": "m-s1",
                "buyer_id": "u-s1",
                "buyer_nick": "王五",
                "text": "想看下蓝色款细节",
                "item_id": "item-blue",
                "image_urls": ["https://img.example/blue.jpg"],
            },
        )
        res = client.get("/api/sessions", params={"q": "王五"}).json()
        assert res["count"] == 1
        assert res["sessions"][0]["buyer_nick"] == "王五"
        assert res["sessions"][0]["item_ids"] == ["item-blue"]
        assert res["sessions"][0]["image_count"] == 1

        by_msg = client.get("/api/sessions", params={"q": "蓝色款"}).json()
        assert by_msg["count"] == 1

        detail = client.get("/api/sessions/u-s1").json()
        assert detail["buyer_nick"] == "王五"
        assert detail["rich_messages"][0]["image_urls"] == ["https://img.example/blue.jpg"]
