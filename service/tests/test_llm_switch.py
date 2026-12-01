"""多供应商 LLM 在 HTTP 层的接线测试：状态查询、运行时切换、自动故障转移、审计。

供应商的客户端用注入的 factory 替换，不联网。
"""

from __future__ import annotations

import json
from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient

from agent.llm import LLMError
from agent.providers import ProviderSpec, load_provider_specs
from config import Settings
from main import create_app
from tests.fakes import FakeLLM
from xianyu.mock import MockXianyuChannel

DEEPSEEK_KEY = "k-deepseek-secret"
QWEN_KEY = "k-qwen-secret"


def providers_json() -> str:
    return json.dumps(
        [
            {
                "name": "deepseek",
                "base_url": "https://api.deepseek.com/v1",
                "model": "deepseek-flash",
                "api_key_env": "DEEPSEEK_API_KEY",
                "priority": 10,
            },
            {
                "name": "qwen",
                "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
                "model": "qwen-plus",
                "api_key_env": "DASHSCOPE_API_KEY",
                "priority": 20,
            },
        ],
        ensure_ascii=False,
    )


# 环境变量名是 pydantic-settings 从字段名推出来的：llm_providers_json -> LLM_PROVIDERS_JSON。
# 我们额外支持更短的 LLM_PROVIDERS（见 config.Settings.llm_providers），这里锁定这个兼容行为。
def test_short_alias_env_is_accepted(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LLM_PROVIDERS_JSON", raising=False)
    monkeypatch.setenv("DEEPSEEK_API_KEY", DEEPSEEK_KEY)
    monkeypatch.setenv(
        "LLM_PROVIDERS",
        json.dumps(
            [
                {
                    "name": "deepseek",
                    "base_url": "https://api.deepseek.com/v1",
                    "model": "deepseek-flash",
                    "api_key_env": "DEEPSEEK_API_KEY",
                    "priority": 10,
                }
            ]
        ),
    )

    specs = load_provider_specs(Settings(_env_file=None))

    assert [spec.name for spec in specs] == ["deepseek"]
    assert specs[0].model == "deepseek-flash"


def test_long_env_takes_precedence_over_short_alias(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DEEPSEEK_API_KEY", DEEPSEEK_KEY)
    monkeypatch.setenv("DASHSCOPE_API_KEY", QWEN_KEY)
    monkeypatch.setenv("LLM_PROVIDERS", providers_json())  # 短名：两家
    monkeypatch.setenv(
        "LLM_PROVIDERS_JSON",
        json.dumps(
            [
                {
                    "name": "only-deepseek",
                    "base_url": "https://api.deepseek.com/v1",
                    "model": "deepseek-flash",
                    "api_key_env": "DEEPSEEK_API_KEY",
                    "priority": 10,
                }
            ]
        ),
    )

    specs = load_provider_specs(Settings(_env_file=None))

    assert [spec.name for spec in specs] == ["only-deepseek"]


def test_injected_client_cannot_be_switched(settings_factory: Callable[..., Settings]) -> None:
    settings = settings_factory()
    app = create_app(settings=settings, channel=MockXianyuChannel(), llm=FakeLLM([]))

    with TestClient(app) as client:
        assert client.get("/api/llm/providers").json() == {"active": "injected", "providers": []}
        response = client.post("/api/llm/switch", json={"name": "qwen"})
        assert response.status_code == 409


def test_failover_then_switch_over_http(
    settings_factory: Callable[..., Settings], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DEEPSEEK_API_KEY", DEEPSEEK_KEY)
    monkeypatch.setenv("DASHSCOPE_API_KEY", QWEN_KEY)
    settings = settings_factory(llm_providers_json=providers_json())
    channel = MockXianyuChannel()
    created: list[str] = []

    def factory(spec: ProviderSpec) -> FakeLLM:
        created.append(spec.name)
        if spec.name == "deepseek":
            return FakeLLM([LLMError("主供应商挂了")])
        return FakeLLM(["备用供应商的回复。"])

    app = create_app(settings=settings, channel=channel, llm_factory=factory)

    with TestClient(app) as client:
        assert client.get("/healthz").json()["llm_active"] == "deepseek"

        reply = client.post(
            "/api/simulate/inbound",
            json={"msg_id": "llm-1", "buyer_id": "b-1", "text": "在吗"},
        )
        assert reply.status_code == 200
        assert reply.json()["status"] == "replied"
        assert reply.json()["reply"] == "备用供应商的回复。"
        assert channel.sent_texts == ["备用供应商的回复。"]

        providers = client.get("/api/llm/providers").json()["providers"]
        deepseek = next(item for item in providers if item["name"] == "deepseek")
        assert deepseek["failures"] == 1
        assert deepseek["last_error"] is not None
        assert "主供应商挂了" in deepseek["last_error"]
        assert deepseek["active"] is True

        switched = client.post("/api/llm/switch", json={"name": "qwen"})
        assert switched.status_code == 200
        assert switched.json()["active"] == "qwen"
        assert client.get("/healthz").json()["llm_active"] == "qwen"

        unknown = client.post("/api/llm/switch", json={"name": "not-exist"})
        assert unknown.status_code == 404

    audit_text = settings.audit_log_path.read_text(encoding="utf-8")
    assert "llm.failover" in audit_text
    assert "llm.switch" in audit_text
    # 密钥绝不能进审计
    assert DEEPSEEK_KEY not in audit_text
    assert QWEN_KEY not in audit_text
    # 懒创建：两家都只在被实际调用时创建
    assert created == ["deepseek", "qwen"]


def test_provider_list_reports_models(
    settings_factory: Callable[..., Settings], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DEEPSEEK_API_KEY", DEEPSEEK_KEY)
    monkeypatch.setenv("DASHSCOPE_API_KEY", QWEN_KEY)
    settings = settings_factory(llm_providers_json=providers_json())
    app = create_app(
        settings=settings,
        channel=MockXianyuChannel(),
        llm_factory=lambda spec: FakeLLM(["ok"]),
    )

    with TestClient(app) as client:
        body = client.get("/api/llm/providers").json()

    assert body["active"] == "deepseek"
    assert [item["name"] for item in body["providers"]] == ["deepseek", "qwen"]
    assert body["providers"][0]["model"] == "deepseek-flash"
    assert body["providers"][0]["failures"] == 0
