"""Agent 工作台后端契约：全局最近 Trace、模型连通性测试及脱敏。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from agent.llm import ChatTurn, LLMError
from agent.providers import ProviderRegistry, ProviderSpec
from config import ConfigError, Settings
from core.agent import AgentTrace, InMemoryTraceStore, JsonlTraceStore
from core.audit import InMemoryAuditLog
from main import create_app
from tests.fakes import FakeLLM

SECRET = "sk-workbench-secret-value"


def _trace(umo: str, event_id: str, ts: str) -> AgentTrace:
    return AgentTrace(umo=umo, event_id=event_id, ts=ts)


def _recent_fixture() -> list[AgentTrace]:
    return [
        _trace("umo-a", "old-a", "2026-12-25T10:00:00+00:00"),
        _trace("umo-b", "new-b", "2026-12-25T12:00:00+00:00"),
        _trace("umo-a", "mid-a", "2026-12-25T11:00:00+00:00"),
        _trace("umo-c", "newest-c", "2026-12-25T13:00:00+00:00"),
    ]


def test_in_memory_trace_store_list_recent_merges_buckets_descending() -> None:
    store = InMemoryTraceStore()
    for trace in _recent_fixture():
        store.record(trace)

    assert [item.event_id for item in store.list_recent(limit=2)] == [
        "newest-c",
        "new-b",
    ]
    assert [item.event_id for item in store.list_recent(limit=50)] == [
        "newest-c",
        "new-b",
        "mid-a",
        "old-a",
    ]
    # 与原有按 UMO 的升序读取保持独立
    assert [item.event_id for item in store.list_by_umo("umo-a")] == ["old-a", "mid-a"]


def test_jsonl_trace_store_list_recent_survives_restart(tmp_path: Path) -> None:
    path = tmp_path / "traces.jsonl"
    writer = JsonlTraceStore(path)
    for trace in _recent_fixture():
        writer.record(trace)

    reader = JsonlTraceStore(path)
    assert [item.event_id for item in reader.list_recent(limit=3)] == [
        "newest-c",
        "new-b",
        "mid-a",
    ]


def test_agent_traces_endpoint_supports_all_and_filtered_queries(settings_factory) -> None:
    app = create_app(settings=settings_factory(), llm=FakeLLM([]))
    with TestClient(app) as client:
        store = app.state.trace_store
        assert isinstance(store, JsonlTraceStore)
        for trace in _recent_fixture():
            store.record(trace)

        all_response = client.get("/api/agent/traces", params={"limit": 2})
        assert all_response.status_code == 200
        all_body = all_response.json()
        assert all_body["umo"] == ""
        assert all_body["count"] == 2
        assert [item["event_id"] for item in all_body["traces"]] == [
            "newest-c",
            "new-b",
        ]

        filtered = client.get(
            "/api/agent/traces",
            params={"umo": "umo-a", "limit": 999},
        )
        assert filtered.status_code == 200
        filtered_body = filtered.json()
        assert filtered_body["umo"] == "umo-a"
        assert filtered_body["count"] == 2
        assert [item["event_id"] for item in filtered_body["traces"]] == [
            "old-a",
            "mid-a",
        ]

        clamped = client.get("/api/agent/traces", params={"limit": 0})
        assert clamped.status_code == 200
        assert clamped.json()["count"] == 1


@pytest.mark.asyncio
async def test_provider_registry_test_provider_success_failure_and_unknown() -> None:
    client = FakeLLM(["OK"])
    registry = ProviderRegistry(
        [
            ProviderSpec(
                name="primary",
                base_url="https://llm.example.test/v1",
                model="test-model",
                api_key=SecretStr(SECRET),
            )
        ],
        factory=lambda _spec: client,
        audit=InMemoryAuditLog(),
    )

    ok, latency_ms, detail = await registry.test_provider("primary")
    assert ok is True
    assert latency_ms >= 0
    assert detail == "连接成功"
    assert client.calls == [("Reply OK only.", [ChatTurn(role="user", content="ping")])]

    broken = ProviderRegistry(
        [
            ProviderSpec(
                name="primary",
                base_url="https://llm.example.test/v1",
                model="test-model",
                api_key=SecretStr(SECRET),
            )
        ],
        factory=lambda _spec: FakeLLM([LLMError(f"upstream rejected {SECRET}")]),
        audit=InMemoryAuditLog(),
    )
    failed, failed_latency, summary = await broken.test_provider("primary")
    assert failed is False
    assert failed_latency >= 0
    assert SECRET not in summary
    assert "***" in summary
    assert summary.startswith("LLMError:")

    with pytest.raises(ConfigError):
        await broken.test_provider("missing")


def _provider_settings(settings_factory, monkeypatch: pytest.MonkeyPatch) -> Settings:
    monkeypatch.setenv("WORKBENCH_LLM_KEY", SECRET)
    return settings_factory(
        llm_providers_json=json.dumps(
            [
                {
                    "name": "primary",
                    "base_url": "https://llm.example.test/v1",
                    "model": "test-model",
                    "api_key_env": "WORKBENCH_LLM_KEY",
                }
            ]
        )
    )


def test_llm_test_endpoint_success_and_unknown(
    settings_factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    created: list[FakeLLM] = []

    def factory(_spec: ProviderSpec) -> FakeLLM:
        client = FakeLLM(["OK"])
        created.append(client)
        return client

    app = create_app(
        settings=_provider_settings(settings_factory, monkeypatch),
        llm_factory=factory,
    )
    with TestClient(app) as client:
        response = client.post("/api/llm/test", json={"name": "primary"})
        assert response.status_code == 200
        body = response.json()
        assert body["ok"] is True
        assert body["name"] == "primary"
        assert body["model"] == "test-model"
        assert isinstance(body["latency_ms"], int)
        assert body["latency_ms"] >= 0
        assert body["detail"] == "连接成功"
        assert SECRET not in response.text

        missing = client.post("/api/llm/test", json={"name": "missing"})
        assert missing.status_code == 404

    assert len(created) == 1
    assert created[0].calls[0][1] == [ChatTurn(role="user", content="ping")]


def test_llm_test_endpoint_redacts_secret_on_failure(
    settings_factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = create_app(
        settings=_provider_settings(settings_factory, monkeypatch),
        llm_factory=lambda _spec: FakeLLM([LLMError(f"upstream rejected {SECRET}")]),
    )
    with TestClient(app) as client:
        response = client.post("/api/llm/test", json={"name": "primary"})

    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is False
    assert body["name"] == "primary"
    assert body["model"] == "test-model"
    assert body["detail"] == "LLMError: upstream rejected ***"
    assert SECRET not in response.text


def test_llm_test_endpoint_rejects_injected_client(settings_factory) -> None:
    app = create_app(settings=settings_factory(), llm=FakeLLM([]))
    with TestClient(app) as client:
        response = client.post("/api/llm/test", json={"name": "primary"})

    assert response.status_code == 409
