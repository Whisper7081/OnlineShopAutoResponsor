"""会话列表接口测试（桌面端「会话监控」页的依赖接口）.

覆盖：空列表、入站后出现会话、状态过滤、按更新时间倒序、limit 截断、非法状态 422。
"""

from __future__ import annotations

from collections.abc import Callable

from fastapi.testclient import TestClient

from config import Settings
from main import create_app
from session.models import BuyerSession, ChatMessage, ChatRole, SessionState
from session.store import InMemorySessionStore
from tests.fakes import FakeLLM
from xianyu.mock import MockXianyuChannel


def _make_app(
    settings_factory: Callable[..., Settings],
    *,
    store: InMemorySessionStore | None = None,
    reply: str = "在的。",
):
    return create_app(
        settings=settings_factory(),
        channel=MockXianyuChannel(),
        llm=FakeLLM([reply]),
        store=store,
    )


def test_sessions_list_is_empty_without_sessions(
    settings_factory: Callable[..., Settings],
) -> None:
    app = _make_app(settings_factory)

    with TestClient(app) as client:
        response = client.get("/api/sessions")

    assert response.status_code == 200
    assert response.json() == {"count": 0, "sessions": []}


def test_sessions_list_after_inbound(settings_factory: Callable[..., Settings]) -> None:
    app = _make_app(settings_factory)

    with TestClient(app) as client:
        client.post(
            "/api/simulate/inbound",
            json={"msg_id": "m-1", "buyer_id": "buyer-9", "text": "这款能刻字吗"},
        )
        body = client.get("/api/sessions").json()

    assert body["count"] == 1
    item = body["sessions"][0]
    assert item["buyer_id"] == "buyer-9"
    assert item["state"] == "auto"
    assert item["message_count"] == 2  # 买家消息 + 自动回复
    assert item["last_message"] == "agent: 在的。"


async def test_sessions_list_filters_sorts_and_limits(
    settings_factory: Callable[..., Settings],
) -> None:
    store = InMemorySessionStore()
    sessions = (
        BuyerSession(
            buyer_id="buyer-old",
            state=SessionState.AUTO,
            updated_at="2026-12-01T08:00:00+00:00",
        ),
        BuyerSession(
            buyer_id="buyer-paused",
            state=SessionState.PAUSED,
            pause_reason="handover",
            updated_at="2026-12-03T08:00:00+00:00",
        ),
        BuyerSession(
            buyer_id="buyer-new",
            state=SessionState.AUTO,
            updated_at="2026-12-04T08:00:00+00:00",
        ),
    )
    for session in sessions:
        session.messages.append(
            ChatMessage(role=ChatRole.BUYER, text="在吗", msg_id=f"m-{session.buyer_id}")
        )
        await store.save(session)

    app = _make_app(settings_factory, store=store)

    with TestClient(app) as client:
        all_body = client.get("/api/sessions").json()
        paused_body = client.get("/api/sessions?state=paused").json()
        limited = client.get("/api/sessions?limit=1").json()
        invalid = client.get("/api/sessions?state=unknown")

    assert all_body["count"] == 3
    assert [item["buyer_id"] for item in all_body["sessions"]] == [
        "buyer-new",
        "buyer-paused",
        "buyer-old",
    ]
    assert paused_body["count"] == 1
    assert paused_body["sessions"][0]["buyer_id"] == "buyer-paused"
    assert paused_body["sessions"][0]["pause_reason"] == "handover"
    # count 是过滤后总数，sessions 只返回 limit 条
    assert limited["count"] == 3
    assert [item["buyer_id"] for item in limited["sessions"]] == ["buyer-new"]
    assert invalid.status_code == 422


def test_sessions_list_does_not_create_sessions(
    settings_factory: Callable[..., Settings],
) -> None:
    """列表是只读的：查询后不能凭空造出会话（区别于详情接口的历史行为）."""
    app = _make_app(settings_factory)

    with TestClient(app) as client:
        first = client.get("/api/sessions").json()
        second = client.get("/api/sessions").json()

    assert first == {"count": 0, "sessions": []}
    assert second == {"count": 0, "sessions": []}
