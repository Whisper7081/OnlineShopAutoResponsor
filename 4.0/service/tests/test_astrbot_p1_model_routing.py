"""AstrBot P1-5：多模型按能力路由（ProviderRegistry 角色池）离线测试。"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from agent.llm import ChatTurn, ToolCompletion
from agent.providers import (
    ProviderConfigError,
    ProviderRegistry,
    ProviderSpec,
    load_provider_specs,
)
from core.audit import InMemoryAuditLog
from main import create_app


def test_load_provider_specs_parses_and_validates_roles(settings_factory) -> None:
    providers_json = json.dumps(
        [
            {
                "name": "fast",
                "base_url": "https://fast/v1",
                "model": "m-fast",
                "api_key_env": "K_FAST",
                "roles": ["Chat_Fast", "chat_fast", "summary"],
                "priority": 1,
            },
            {
                "name": "generic",
                "base_url": "https://gen/v1",
                "model": "m-gen",
                "api_key_env": "K_GEN",
                "priority": 2,
            },
        ]
    )
    settings = settings_factory(llm_providers_json=providers_json)
    specs = load_provider_specs(settings, env={"K_FAST": "sk-1", "K_GEN": "sk-2"})
    assert specs[0].roles == ("chat_fast", "summary")
    assert specs[1].roles == ()

    bad_settings = settings_factory(
        llm_providers_json=json.dumps(
            [
                {
                    "name": "bad",
                    "base_url": "https://b/v1",
                    "model": "m",
                    "api_key_env": "K",
                    "roles": "chat_fast",
                }
            ]
        )
    )
    with pytest.raises(ProviderConfigError):
        load_provider_specs(bad_settings, env={"K": "sk"})


@pytest.mark.asyncio
async def test_provider_registry_role_routing_and_failover() -> None:
    calls: list[str] = []

    class _NamedClient:
        def __init__(self, name: str, fail: bool = False) -> None:
            self._name = name
            self._fail = fail

        async def complete(self, *, system: str, turns: Sequence[ChatTurn]) -> str:
            calls.append(self._name)
            if self._fail:
                raise RuntimeError("boom")
            return f"from:{self._name}"

        async def complete_with_tools(
            self,
            *,
            system: str,
            messages: Sequence[Mapping[str, Any]],
            tools: Sequence[Mapping[str, Any]],
        ) -> ToolCompletion:
            calls.append(f"tools:{self._name}")
            return ToolCompletion(content=f"tools:{self._name}")

    specs = [
        ProviderSpec(
            name="fast",
            base_url="https://fast/v1",
            model="m-fast",
            api_key=SecretStr("k1"),
            priority=1,
            roles=("chat_fast",),
        ),
        ProviderSpec(
            name="agent_broken",
            base_url="https://agent/v1",
            model="m-agent",
            api_key=SecretStr("k2"),
            priority=2,
            roles=("chat_agent",),
        ),
        ProviderSpec(
            name="vl",
            base_url="https://vl/v1",
            model="m-vl",
            api_key=SecretStr("k3"),
            priority=3,
            roles=("vision",),
        ),
        ProviderSpec(
            name="generic",
            base_url="https://gen/v1",
            model="m-gen",
            api_key=SecretStr("k4"),
            priority=4,
            roles=(),
        ),
    ]
    audit = InMemoryAuditLog()
    registry = ProviderRegistry(
        specs,
        factory=lambda s: _NamedClient(s.name, fail=(s.name == "agent_broken")),
        audit=audit,
    )

    assert await registry.for_role("chat_fast").complete(system="s", turns=[]) == "from:fast"
    assert await registry.for_role("vision").complete(system="s", turns=[]) == "from:vl"
    # agent_broken 失败后自动 failover 到通用供应商 generic
    assert await registry.for_role("chat_agent").complete(system="s", turns=[]) == "from:generic"
    assert "llm.failover" in audit.events()
    # 未匹配角色回退全部供应商顺序
    assert await registry.for_role("unknown_role").complete(system="s", turns=[]) == "from:generic"
    # complete_with_tools 同样按角色路由
    tc = await registry.for_role("vision").complete_with_tools(
        system="s", messages=[{"role": "user", "content": "hi"}], tools=[]
    )
    assert tc.content == "tools:vl"


def test_support_agent_and_api_use_provider_roles(settings_factory) -> None:
    providers_json = json.dumps(
        [
            {
                "name": "fast",
                "base_url": "https://fast/v1",
                "model": "m-fast",
                "roles": ["chat_fast"],
                "priority": 1,
            },
            {
                "name": "vl",
                "base_url": "https://vl/v1",
                "model": "m-vl",
                "roles": ["vision"],
                "priority": 2,
            },
        ]
    )
    called_by: list[str] = []

    class _NamedFake:
        def __init__(self, name: str) -> None:
            self._name = name

        async def complete(self, *, system: str, turns: Sequence[ChatTurn]) -> str:
            called_by.append(self._name)
            return "好的，亲。"

    app = create_app(
        settings=settings_factory(
            llm_providers_json=providers_json,
            vision_understanding_enabled=True,
        ),
        llm_factory=lambda spec: _NamedFake(spec.name),
    )
    with TestClient(app) as client:
        # 1. /api/llm/providers 暴露 roles
        res_p = client.get("/api/llm/providers")
        assert res_p.status_code == 200
        by_name = {p["name"]: p for p in res_p.json()["providers"]}
        assert by_name["fast"]["roles"] == ["chat_fast"]
        assert by_name["vl"]["roles"] == ["vision"]

        # 2. 纯文本走 fast，带图咨询走 vl
        r1 = client.post(
            "/api/simulate/inbound",
            json={"msg_id": "role-1", "buyer_id": "b-role", "text": "在吗"},
        )
        assert r1.status_code == 200
        r2 = client.post(
            "/api/simulate/inbound",
            json={
                "msg_id": "role-2",
                "buyer_id": "b-role",
                "text": "这个有现货吗",
                "image_urls": ["https://img.example/x.jpg"],
            },
        )
        assert r2.status_code == 200
        assert called_by == ["fast", "vl"]
