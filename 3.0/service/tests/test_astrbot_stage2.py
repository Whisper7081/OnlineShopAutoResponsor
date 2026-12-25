"""AstrBot 阶段 2（多平台收拢 + FastAPI Schema/Trace 契约）离线测试。"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from core.agent import AgentTrace, InMemoryTraceStore, TraceStep
from core.audit import InMemoryAuditLog
from core.channel_adapters import build_default_adapter_manager
from main import create_app


@pytest.mark.asyncio
async def test_default_adapter_manager_routes_all_four_platforms() -> None:
    sent: list[tuple[str, str, str, str]] = []

    def _make_sender(ch: str):
        async def _send(target_id: str, text: str, target_type: str) -> None:
            sent.append((ch, target_type, target_id, text))

        return _send

    audit = InMemoryAuditLog()
    mgr = build_default_adapter_manager(
        audit=audit,
        xianyu_backend="mock",
        xianyu_send=_make_sender("xianyu"),
        qq_configured=True,
        qq_send=_make_sender("qq"),
        wecom_configured=True,
        wecom_send=_make_sender("wecom"),
        wechat_configured=True,
        wechat_send=_make_sender("wechat"),
    )
    assert set(mgr.list_ids()) == {
        "xianyu_default",
        "qq_default",
        "wecom_default",
        "wechat_default",
    }

    await mgr.start_all()
    await mgr.send_by_umo("xianyu_default:buyer:b-1", "hi buyer")
    await mgr.send_by_umo("qq_default:group:g-1", "hi qq")
    await mgr.send_by_umo("wecom_default:chat:c-1", "hi wecom")
    await mgr.send_by_umo("wechat_default:room:r-1", "hi wechat")
    assert sent == [
        ("xianyu", "buyer", "b-1", "hi buyer"),
        ("qq", "group", "g-1", "hi qq"),
        ("wecom", "chat", "c-1", "hi wecom"),
        ("wechat", "room", "r-1", "hi wechat"),
    ]

    schemas = mgr.config_schemas()
    assert any(f["key"] == "XIANYU_COOKIE" and f["is_secret"] for f in schemas["xianyu_default"])
    assert any(f["key"] == "QQ_BOT_SECRET" and f["is_secret"] for f in schemas["qq_default"])
    assert any(f["key"] == "WECOM_BOT_SECRET" and f["is_secret"] for f in schemas["wecom_default"])
    assert any(
        f["key"] == "WECHAT_NOTIFY_TARGETS" and f["is_secret"] for f in schemas["wechat_default"]
    )
    await mgr.stop_all()


def test_fastapi_adapter_and_trace_contracts(settings_factory) -> None:
    class _FakeLLM:
        async def complete(self, *, system: str, turns) -> str:
            return "稍等，我帮您确认一下"

    app = create_app(settings=settings_factory(), llm=_FakeLLM())
    with TestClient(app) as client:
        # 1. Schemas
        res_schemas = client.get("/api/adapters/schemas")
        assert res_schemas.status_code == 200
        schema_data = res_schemas.json()["schemas"]
        assert set(schema_data.keys()) == {
            "xianyu_default",
            "qq_default",
            "wecom_default",
            "wechat_default",
        }

        # 2. List & health
        res_list = client.get("/api/adapters")
        assert res_list.status_code == 200
        body = res_list.json()
        assert body["count"] == 4
        by_id = {item["instance_id"]: item for item in body["adapters"]}
        assert by_id["xianyu_default"]["running"] is True
        assert by_id["xianyu_default"]["healthy"] is True

        # 3. Toggle stop/start + 404
        res_stop = client.post("/api/adapters/xianyu_default/toggle", json={"enabled": False})
        assert res_stop.status_code == 200
        assert res_stop.json()["running"] is False

        res_start = client.post("/api/adapters/xianyu_default/toggle", json={"enabled": True})
        assert res_start.status_code == 200
        assert res_start.json()["running"] is True

        res_404 = client.post("/api/adapters/nonexistent/toggle", json={"enabled": True})
        assert res_404.status_code == 404

        # 未配置的 qq_default 禁止启动，返回 409
        res_409 = client.post("/api/adapters/qq_default/toggle", json={"enabled": True})
        assert res_409.status_code == 409

        # 4. Traces（手动记录 + URL 编码查询）
        store: InMemoryTraceStore = app.state.trace_store
        store.record(
            AgentTrace(
                umo="xianyu_default:buyer:b-9",
                event_id="evt-9",
                matched_rules=["rule-实价"],
                steps=[TraceStep(step=1, kind="final_reply", summary="生成回复", ok=True)],
            )
        )
        res_traces = client.get("/api/sessions/xianyu_default%3Abuyer%3Ab-9/traces")
        assert res_traces.status_code == 200
        tdata = res_traces.json()
        assert tdata["count"] == 1
        assert tdata["traces"][0]["matched_rules"] == ["rule-实价"]
        assert tdata["traces"][0]["steps"][0]["kind"] == "final_reply"

        # 5. 端到端闭环：/api/simulate/inbound -> SupportAgent -> TraceStore 自动落盘
        sim_res = client.post(
            "/api/simulate/inbound",
            json={
                "msg_id": "m-trace-1",
                "buyer_id": "buyer-e2e",
                "text": "这个多少钱",
            },
        )
        assert sim_res.status_code == 200
        e2e_traces = client.get("/api/sessions/xianyu_default%3Abuyer%3Abuyer-e2e/traces")
        assert e2e_traces.status_code == 200
        assert e2e_traces.json()["count"] == 1
        assert e2e_traces.json()["traces"][0]["event_id"] == "m-trace-1"

        # 6. 护栏拦截也真实落轨迹
        class _BadLLM:
            async def complete(self, *, system: str, turns) -> str:
                return "最低价包邮，今天保证发货！"

        app.state.agent._llm = _BadLLM()
        sim_bad = client.post(
            "/api/simulate/inbound",
            json={
                "msg_id": "m-trace-2",
                "buyer_id": "buyer-e2e",
                "text": "能便宜吗",
            },
        )
        assert sim_bad.status_code == 200
        e2e_traces2 = client.get("/api/sessions/xianyu_default%3Abuyer%3Abuyer-e2e/traces").json()
        assert e2e_traces2["count"] == 2
        assert e2e_traces2["traces"][1]["guard_blocked"] is True
        assert e2e_traces2["traces"][1]["escalated"] is True
