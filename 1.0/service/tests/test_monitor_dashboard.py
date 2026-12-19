"""看板抓取（P3，@experimental）测试：指标提取、注入 runner、接口开关。"""

from __future__ import annotations

from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient

from config import Settings
from main import create_app
from monitor.dashboard import extract_metrics, scrape_dashboard
from tests.fakes import FakeLLM
from xianyu.mock import MockXianyuChannel


def test_extract_metrics_common_labels() -> None:
    text = "今日销售额：¥1,234.56\n订单数 12\n访客数: 88\n待发货 3\n其他文字"
    metrics = {item.label: item.value for item in extract_metrics(text)}
    assert metrics["销售额"] == "1,234.56"
    assert metrics["订单数"] == "12"
    assert metrics["访客数"] == "88"
    assert metrics["待发货"] == "3"


def test_extract_metrics_empty() -> None:
    assert extract_metrics("没有任何指标") == ()


async def test_scrape_dashboard_with_injected_runner() -> None:
    calls: list[tuple[str, float, bool, str]] = []

    def runner(url: str, timeout: float, headless: bool, cookie: str) -> dict[str, object]:
        calls.append((url, timeout, headless, cookie))
        return {
            "ok": True,
            "title": "鱼小铺看板",
            "text_excerpt": "销售额：100 订单数：2",
            "url": url,
        }

    snapshot = await scrape_dashboard(
        "https://example.com/dashboard",
        cookie_header="unb=1; _m_h5_tk=abc",
        timeout_seconds=5,
        headless=True,
        runner=runner,
    )

    assert snapshot.ok is True
    assert snapshot.title == "鱼小铺看板"
    assert {m.label for m in snapshot.metrics} == {"销售额", "订单数"}
    assert "抓取值" in snapshot.note
    assert calls == [("https://example.com/dashboard", 5, True, "unb=1; _m_h5_tk=abc")]


async def test_scrape_dashboard_runner_failure_is_readable() -> None:
    snapshot = await scrape_dashboard(
        "https://example.com/dashboard",
        runner=lambda *args: {"ok": False, "error": "抓取失败：TimeoutError"},
    )
    assert snapshot.ok is False
    assert snapshot.error is not None and "TimeoutError" in snapshot.error


async def test_scrape_dashboard_requires_url() -> None:
    snapshot = await scrape_dashboard("  ")
    assert snapshot.ok is False
    assert "未配置" in (snapshot.error or "")


def test_dashboard_endpoint_disabled_by_default(
    settings_factory: Callable[..., Settings],
) -> None:
    app = create_app(
        settings=settings_factory(), channel=MockXianyuChannel(), llm=FakeLLM([])
    )

    with TestClient(app) as client:
        response = client.get("/api/monitor/dashboard")

    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is False
    assert "未启用" in body["note"]


def test_dashboard_endpoint_missing_url(
    settings_factory: Callable[..., Settings],
) -> None:
    settings = settings_factory(dashboard_enabled=True)
    app = create_app(settings=settings, channel=MockXianyuChannel(), llm=FakeLLM([]))

    with TestClient(app) as client:
        response = client.get("/api/monitor/dashboard")

    assert response.status_code == 200
    assert response.json()["ok"] is False
    assert "DASHBOARD_URL" in response.json()["note"]


@pytest.mark.parametrize("enabled", [False, True])
def test_dashboard_config_defaults(
    settings_factory: Callable[..., Settings], enabled: bool
) -> None:
    settings = settings_factory(dashboard_enabled=enabled)
    assert settings.dashboard_enabled is enabled
    assert settings.dashboard_url == ""
