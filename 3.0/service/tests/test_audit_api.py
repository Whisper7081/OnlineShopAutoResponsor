"""审计查询接口测试（桌面端告警/审计页的依赖接口）.

覆盖：空审计、时间倒序、按事件名/买家过滤、limit 截断与未知事件返回空。
"""

from __future__ import annotations

from collections.abc import Callable

from fastapi.testclient import TestClient

from config import Settings
from main import create_app
from tests.fakes import FakeLLM
from xianyu.mock import MockXianyuChannel


def _make_app(settings_factory: Callable[..., Settings]):
    return create_app(
        settings=settings_factory(),
        channel=MockXianyuChannel(),
        llm=FakeLLM(["在的。"]),
    )


def test_audit_empty_on_fresh_app(settings_factory: Callable[..., Settings]) -> None:
    app = _make_app(settings_factory)

    with TestClient(app) as client:
        empty = client.get("/api/audit").json()
        unknown = client.get("/api/audit?event=no.such.event").json()

    assert empty == {"count": 0, "entries": [], "invalid_lines": 0}
    assert unknown == {"count": 0, "entries": [], "invalid_lines": 0}


def test_audit_newest_first_and_filters(settings_factory: Callable[..., Settings]) -> None:
    app = _make_app(settings_factory)

    with TestClient(app) as client:
        client.post(
            "/api/simulate/inbound",
            json={"msg_id": "m-1", "buyer_id": "buyer-1", "text": "在吗"},
        )
        all_body = client.get("/api/audit").json()
        filtered = client.get("/api/audit?event=message.recorded").json()
        by_buyer = client.get("/api/audit?buyer_id=buyer-1").json()
        reply = client.get("/api/audit?event=reply.sent&limit=1").json()
        limited = client.get("/api/audit?limit=1").json()

    events = [entry["event"] for entry in all_body["entries"]]
    assert "message.recorded" in events
    assert "reply.sent" in events
    # 新→旧：reply.sent 在 message.recorded 之后写入，倒序应排在前面
    assert events.index("reply.sent") < events.index("message.recorded")
    assert all_body["count"] == len(all_body["entries"])

    assert filtered["count"] >= 1
    assert {entry["event"] for entry in filtered["entries"]} == {"message.recorded"}

    assert by_buyer["count"] >= 1
    assert all(
        entry["target"] == "buyer-1" or entry["actor"] == "buyer-1" for entry in by_buyer["entries"]
    )

    # count 是过滤后总数，entries 只返回 limit 条
    assert limited["count"] == all_body["count"]
    assert len(limited["entries"]) == 1
    assert limited["entries"][0]["event"] == "api.write.finished"
    assert reply["count"] == 1
    assert reply["entries"][0]["summary"] == "reply.sent（正文保存在业务记录）"
