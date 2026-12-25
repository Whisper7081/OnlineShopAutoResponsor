"""AstrBot P0-4：JsonlTraceStore 持久化落盘与跨重启恢复离线测试。"""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from config import SERVICE_DIR, Settings
from core.agent import AgentTrace, JsonlTraceStore, TraceStep
from main import create_app
from tests.fakes import FakeLLM


def test_jsonl_trace_store_roundtrip_across_instances(tmp_path: Path) -> None:
    path = tmp_path / "nested" / "traces.jsonl"
    writer = JsonlTraceStore(path)
    original = AgentTrace(
        umo="xianyu_default:buyer:b-101",
        event_id="evt-101",
        matched_rules=["价格说明", "发货时效"],
        steps=[
            TraceStep(
                step=1,
                kind="tool_call",
                tool_name="get_item_knowledge",
                access="read",
                summary="命中商品 item-1",
                ok=True,
                duration_ms=12,
            ),
            TraceStep(
                step=2,
                kind="final_reply",
                summary="生成回复 (10 字)",
                ok=True,
                duration_ms=45,
            ),
        ],
        guard_blocked=True,
        guard_reasons=["禁止承诺交期"],
        escalated=True,
        escalation_reason="guard:delivery_promise",
        total_ms=57,
        ts="2026-12-25T14:50:00+00:00",
    )
    writer.record(original)

    # 模拟进程重启：新建实例重新读取同一文件
    reader = JsonlTraceStore(path)
    items = reader.list_by_umo("xianyu_default:buyer:b-101")
    assert len(items) == 1
    assert items[0].to_dict() == original.to_dict()
    assert reader.list_by_umo("xianyu_default:buyer:other") == []


def test_jsonl_trace_store_tolerates_corrupt_lines_and_caps_per_umo(tmp_path: Path) -> None:
    path = tmp_path / "traces.jsonl"
    store = JsonlTraceStore(path, max_per_umo=3)
    for i in range(1, 5):
        store.record(AgentTrace(umo="xianyu_default:buyer:cap", event_id=f"e-{i}"))

    # 混入空行、损坏 JSON 与非对象 JSON
    with path.open("a", encoding="utf-8") as fh:
        fh.write("\n")
        fh.write("{corrupted-json\n")
        fh.write("[1, 2, 3]\n")

    reloaded = JsonlTraceStore(path, max_per_umo=3)
    kept = reloaded.list_by_umo("xianyu_default:buyer:cap")
    assert [t.event_id for t in kept] == ["e-2", "e-3", "e-4"]
    limited = reloaded.list_by_umo("xianyu_default:buyer:cap", limit=2)
    assert [t.event_id for t in limited] == ["e-3", "e-4"]


def test_fastapi_traces_persist_across_app_restart(settings_factory, tmp_path: Path) -> None:
    trace_path = tmp_path / "persist-traces.jsonl"
    settings = settings_factory(trace_log_path=trace_path)

    app1 = create_app(settings=settings, llm=FakeLLM(["亲，这款有现货的。"]))
    with TestClient(app1) as client1:
        assert isinstance(app1.state.trace_store, JsonlTraceStore)
        res = client1.post(
            "/api/simulate/inbound",
            json={"msg_id": "m-persist-1", "buyer_id": "b-persist", "text": "有现货吗"},
        )
        assert res.status_code == 200
    assert trace_path.exists()

    app2 = create_app(settings=settings, llm=FakeLLM(["ok"]))
    with TestClient(app2) as client2:
        got = client2.get("/api/sessions/xianyu_default%3Abuyer%3Ab-persist/traces")
        assert got.status_code == 200
        body = got.json()
        assert body["count"] == 1
        assert body["traces"][0]["event_id"] == "m-persist-1"


def test_settings_blank_trace_log_path_falls_back_to_default() -> None:
    cfg = Settings(
        _env_file=None,  # type: ignore[call-arg]
        trace_log_path="",  # type: ignore[arg-type]
    )
    assert cfg.trace_log_path == SERVICE_DIR / "data" / "traces.jsonl"
