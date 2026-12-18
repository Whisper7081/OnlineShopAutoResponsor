"""多供应商 LLM 注册表测试。

覆盖：单/多供应商配置解析、非法配置、故障转移、运行时切换、懒创建、
关闭语义，以及 api_key 不泄漏（审计 / 异常 / repr）。
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Mapping, Sequence

import pytest
from pydantic import SecretStr

from agent.llm import ChatTurn, LLMError
from agent.providers import (
    ClientFactory,
    ProviderConfigError,
    ProviderRegistry,
    ProviderSpec,
    ProviderStatus,
    load_provider_specs,
)
from config import ConfigError, Settings
from core.audit import InMemoryAuditLog

SINGLE_KEY = "sk-single-key"
SETTINGS_FALLBACK_KEY = "sk-settings-fallback"
LEAK_KEY = "sk-super-secret-key-value"


# --------------------------------------------------------------------- 基座
def _settings(**overrides: object) -> Settings:
    """测试用 Settings：禁用 .env 文件，LLM 相关字段一律显式给值。"""
    base: dict[str, object] = {
        "_env_file": None,
        "llm_api_key": SINGLE_KEY,
        "llm_base_url": "https://single.example.test/v1",
        "llm_model": "single-model",
        "llm_extra_body": '{"thinking": {"type": "disabled"}}',
        "llm_providers_json": "",
        "llm_provider": "",
    }
    base.update(overrides)
    return Settings(**base)


def _spec(name: str, *, priority: int = 100, api_key: str = "sk-provider-key") -> ProviderSpec:
    return ProviderSpec(
        name=name,
        base_url=f"https://{name}.example.test/v1",
        model=f"{name}-model",
        api_key=SecretStr(api_key),
        priority=priority,
    )


class FakeClient:
    """可编排的假客户端：results 元素是异常实例时抛出，用完后继续抛 LLMError。"""

    def __init__(self, name: str, results: Sequence[str | Exception]) -> None:
        self.name = name
        self._results: list[str | Exception] = list(results)
        self.calls = 0
        self.closed = False

    async def complete(self, *, system: str, turns: Sequence[ChatTurn]) -> str:
        self.calls += 1
        await asyncio.sleep(0)  # 给并发用例制造交错点
        if not self._results:
            raise LLMError(f"{self.name} 没有更多预设结果")
        result = self._results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    async def aclose(self) -> None:
        self.closed = True


class RecordingFactory:
    """记录 client 创建顺序，并按 provider 名发放预编排结果。"""

    def __init__(self, results: Mapping[str, Sequence[str | Exception]] | None = None) -> None:
        self._results = {name: list(items) for name, items in (results or {}).items()}
        self.created: list[str] = []
        self.clients: dict[str, FakeClient] = {}

    def __call__(self, spec: ProviderSpec) -> FakeClient:
        self.created.append(spec.name)
        client = FakeClient(spec.name, self._results.get(spec.name, []))
        self.clients[spec.name] = client
        return client


def _registry(
    specs: Sequence[ProviderSpec],
    factory: ClientFactory,
    audit: InMemoryAuditLog | None = None,
    *,
    active: str | None = None,
) -> ProviderRegistry:
    return ProviderRegistry(
        specs, factory=factory, audit=audit or InMemoryAuditLog(), active=active
    )


# ------------------------------------------------------------- 1. 单供应商模式
def test_single_provider_mode_returns_default_spec() -> None:
    specs = load_provider_specs(_settings())

    assert len(specs) == 1
    spec = specs[0]
    assert spec.name == "default"
    assert spec.base_url == "https://single.example.test/v1"
    assert spec.model == "single-model"
    assert spec.priority == 0
    assert spec.api_key.get_secret_value() == SINGLE_KEY
    assert dict(spec.extra_body) == {"thinking": {"type": "disabled"}}


def test_single_provider_mode_missing_key_raises_original_config_error() -> None:
    with pytest.raises(ConfigError) as excinfo:
        load_provider_specs(_settings(llm_api_key=""), env={})

    # 单供应商模式必须走 Settings.require_llm()，不是 ProviderConfigError
    assert not isinstance(excinfo.value, ProviderConfigError)
    assert "LLM_API_KEY" in str(excinfo.value)


@pytest.mark.parametrize(
    "override",
    [
        {"llm_api_key": ""},
        {"llm_base_url": ""},
        {"llm_model": "   "},
    ],
)
def test_single_provider_mode_requires_all_fields(override: dict[str, str]) -> None:
    with pytest.raises(ConfigError):
        load_provider_specs(_settings(**override), env={})


@pytest.mark.parametrize("raw_extra", ["{oops", "[1, 2]", '"text"'])
def test_single_provider_mode_invalid_extra_body_raises(raw_extra: str) -> None:
    with pytest.raises(ProviderConfigError):
        load_provider_specs(_settings(llm_extra_body=raw_extra), env={})


# --------------------------------------------------------------- 2. 多供应商
def test_multi_provider_sorted_by_priority_and_reads_env_keys() -> None:
    providers = [
        {
            "name": "qwen",
            "base_url": "https://qwen.example.test/v1",
            "model": "qwen-plus",
            "api_key_env": "QWEN_KEY",
            "priority": 20,
        },
        {
            "name": "deepseek",
            "base_url": "https://ds.example.test/v1",
            "model": "deepseek-flash",
            "api_key_env": "DEEPSEEK_KEY",
            "priority": 10,
            "extra_body": {"thinking": {"type": "disabled"}},
        },
    ]
    settings = _settings(llm_providers_json=json.dumps(providers), llm_api_key="")

    specs = load_provider_specs(settings, env={"DEEPSEEK_KEY": "sk-ds", "QWEN_KEY": "sk-qwen"})

    assert [spec.name for spec in specs] == ["deepseek", "qwen"]
    assert specs[0].api_key.get_secret_value() == "sk-ds"
    assert specs[0].priority == 10
    assert dict(specs[0].extra_body) == {"thinking": {"type": "disabled"}}
    assert specs[1].api_key.get_secret_value() == "sk-qwen"
    assert specs[1].priority == 20
    assert dict(specs[1].extra_body) == {}


def test_multi_provider_same_priority_sorted_by_name() -> None:
    providers = [
        {"name": "zeta", "base_url": "https://z.example.test/v1", "model": "m"},
        {"name": "alpha", "base_url": "https://a.example.test/v1", "model": "m"},
    ]
    settings = _settings(llm_providers_json=json.dumps(providers))

    specs = load_provider_specs(settings, env={})

    assert [spec.name for spec in specs] == ["alpha", "zeta"]


def test_missing_api_key_env_falls_back_to_settings_key() -> None:
    providers = [
        {
            "name": "solo",
            "base_url": "https://solo.example.test/v1",
            "model": "m",
            "api_key_env": "ABSENT_KEY",
        },
    ]
    settings = _settings(
        llm_providers_json=json.dumps(providers), llm_api_key=SETTINGS_FALLBACK_KEY
    )

    specs = load_provider_specs(settings, env={})

    assert len(specs) == 1
    assert specs[0].api_key.get_secret_value() == SETTINGS_FALLBACK_KEY


def test_blank_env_key_falls_back_to_settings_key() -> None:
    providers = [
        {
            "name": "blank",
            "base_url": "https://blank.example.test/v1",
            "model": "m",
            "api_key_env": "BLANK_KEY",
        },
    ]
    settings = _settings(
        llm_providers_json=json.dumps(providers), llm_api_key=SETTINGS_FALLBACK_KEY
    )

    specs = load_provider_specs(settings, env={"BLANK_KEY": "   "})

    assert specs[0].api_key.get_secret_value() == SETTINGS_FALLBACK_KEY


def test_provider_without_any_key_is_skipped_with_warning(
    caplog: pytest.LogCaptureFixture,
) -> None:
    providers = [
        {
            "name": "keyless",
            "base_url": "https://keyless.example.test/v1",
            "model": "m",
            "api_key_env": "MISSING_KEY",
            "priority": 10,
        },
        {
            "name": "ready",
            "base_url": "https://ready.example.test/v1",
            "model": "m",
            "api_key_env": "READY_KEY",
            "priority": 20,
        },
    ]
    settings = _settings(llm_providers_json=json.dumps(providers), llm_api_key="")

    with caplog.at_level(logging.WARNING, logger="agent.providers"):
        specs = load_provider_specs(settings, env={"READY_KEY": "sk-ready"})

    assert [spec.name for spec in specs] == ["ready"]
    warnings = [record for record in caplog.records if record.levelno == logging.WARNING]
    assert len(warnings) == 1
    message = warnings[0].getMessage()
    assert "keyless" in message
    assert "MISSING_KEY" in message
    assert "sk-" not in message


def test_provider_without_api_key_env_warns_name_only(caplog: pytest.LogCaptureFixture) -> None:
    providers = [{"name": "nokey", "base_url": "https://n.example.test/v1", "model": "m"}]
    settings = _settings(llm_providers_json=json.dumps(providers), llm_api_key="")

    with caplog.at_level(logging.WARNING, logger="agent.providers"):
        with pytest.raises(ProviderConfigError):
            load_provider_specs(settings, env={})

    assert any("nokey" in record.getMessage() for record in caplog.records)


def test_disabled_provider_is_skipped_without_warning(caplog: pytest.LogCaptureFixture) -> None:
    providers = [
        {
            "name": "off",
            "base_url": "https://off.example.test/v1",
            "model": "m",
            "enabled": False,
            "api_key_env": "ANY_KEY",
        },
        {
            "name": "on",
            "base_url": "https://on.example.test/v1",
            "model": "m",
            "api_key_env": "ON_KEY",
        },
    ]
    settings = _settings(llm_providers_json=json.dumps(providers), llm_api_key="")

    with caplog.at_level(logging.WARNING, logger="agent.providers"):
        specs = load_provider_specs(settings, env={"ON_KEY": "sk-on"})

    assert [spec.name for spec in specs] == ["on"]
    assert [record for record in caplog.records if record.levelno >= logging.WARNING] == []


def test_all_providers_without_keys_raises() -> None:
    providers = [
        {
            "name": "a",
            "base_url": "https://a.example.test/v1",
            "model": "m",
            "api_key_env": "A_KEY",
        },
        {
            "name": "b",
            "base_url": "https://b.example.test/v1",
            "model": "m",
            "api_key_env": "B_KEY",
        },
    ]
    settings = _settings(llm_providers_json=json.dumps(providers), llm_api_key="")

    with pytest.raises(ProviderConfigError) as excinfo:
        load_provider_specs(settings, env={})

    assert "没有可用的 LLM 供应商" in str(excinfo.value)


def test_env_defaults_to_os_environ(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PROVIDERS_DEFAULT_ENV_KEY", "sk-from-os")
    providers = [
        {
            "name": "oskey",
            "base_url": "https://os.example.test/v1",
            "model": "m",
            "api_key_env": "PROVIDERS_DEFAULT_ENV_KEY",
        },
    ]
    settings = _settings(llm_providers_json=json.dumps(providers), llm_api_key="")

    specs = load_provider_specs(settings)

    assert specs[0].api_key.get_secret_value() == "sk-from-os"


# ------------------------------------------------------------ 3. 非法多供应商配置
_INVALID_MULTI_PAYLOADS = [
    "not json at all",
    '{"name": "a"}',
    json.dumps([42]),
    json.dumps([{"base_url": "u", "model": "m"}]),
    json.dumps([{"name": "a", "model": "m"}]),
    json.dumps([{"name": "a", "base_url": "u"}]),
    json.dumps([{"name": "", "base_url": "u", "model": "m"}]),
    json.dumps([{"name": 1, "base_url": "u", "model": "m"}]),
    json.dumps(
        [
            {"name": "dup", "base_url": "https://dup.example.test/v1", "model": "m"},
            {"name": "dup", "base_url": "https://dup2.example.test/v1", "model": "m"},
        ]
    ),
    json.dumps([{"name": "a", "base_url": "u", "model": "m", "priority": "10"}]),
    json.dumps([{"name": "a", "base_url": "u", "model": "m", "priority": True}]),
    json.dumps([{"name": "a", "base_url": "u", "model": "m", "priority": 1.5}]),
    json.dumps([{"name": "a", "base_url": "u", "model": "m", "extra_body": "x"}]),
    json.dumps([{"name": "a", "base_url": "u", "model": "m", "extra_body": [1]}]),
]


@pytest.mark.parametrize("payload", _INVALID_MULTI_PAYLOADS)
def test_invalid_multi_provider_config_raises(payload: str) -> None:
    # 给一个可回退的 settings key：结构错误必须在“缺 key 跳过”之前暴露
    settings = _settings(llm_providers_json=payload, llm_api_key=SETTINGS_FALLBACK_KEY)

    with pytest.raises(ProviderConfigError):
        load_provider_specs(settings, env={})


def test_provider_config_error_is_config_error_subclass() -> None:
    assert issubclass(ProviderConfigError, ConfigError)


# ------------------------------------------------------------------ 4. 故障转移
async def test_failover_tries_next_provider_and_audits() -> None:
    specs = [_spec("primary", priority=10), _spec("backup", priority=20)]
    factory = RecordingFactory({"primary": [LLMError("boom")], "backup": ["备用回复"]})
    audit = InMemoryAuditLog()
    registry = _registry(specs, factory, audit)

    reply = await registry.complete(system="SYSTEM", turns=[ChatTurn(role="user", content="在吗")])

    assert reply == "备用回复"
    assert factory.created == ["primary", "backup"]
    assert audit.events() == ["llm.failover"]

    entry = audit.entries[0]
    assert entry.event == "llm.failover"
    assert entry.actor == "llm"
    assert entry.result == "failed"
    assert entry.summary == "primary -> backup"
    assert entry.extra == {"from": "primary", "to": "backup", "error": "LLMError: boom"}

    statuses = {status.name: status for status in registry.status()}
    assert statuses["primary"].failures == 1
    assert statuses["primary"].last_error == "LLMError: boom"
    assert statuses["primary"].active is True  # 故障转移不改写 active
    assert statuses["backup"].failures == 0
    assert statuses["backup"].last_error is None
    assert statuses["backup"].model == "backup-model"


async def test_success_clears_last_error_and_keeps_failure_count() -> None:
    factory = RecordingFactory({"only": [LLMError("first boom"), "second ok"]})
    registry = _registry([_spec("only")], factory, InMemoryAuditLog())

    with pytest.raises(LLMError):
        await registry.complete(system="SYSTEM", turns=[])

    status = registry.status()[0]
    assert status.failures == 1
    assert status.last_error == "LLMError: first boom"

    assert await registry.complete(system="SYSTEM", turns=[]) == "second ok"
    status = registry.status()[0]
    assert status.failures == 1
    assert status.last_error is None


async def test_non_llm_exception_counts_as_failure() -> None:
    specs = [_spec("broken", priority=10), _spec("healthy", priority=20)]
    factory = RecordingFactory({"broken": [RuntimeError("kaboom")], "healthy": ["ok"]})
    registry = _registry(specs, factory, InMemoryAuditLog())

    assert await registry.complete(system="SYSTEM", turns=[]) == "ok"

    status = registry.status()[0]
    assert status.failures == 1
    assert status.last_error == "RuntimeError: kaboom"


async def test_cancelled_error_is_not_swallowed() -> None:
    class CancelClient(FakeClient):
        async def complete(self, *, system: str, turns: Sequence[ChatTurn]) -> str:
            raise asyncio.CancelledError

    def factory(spec: ProviderSpec) -> FakeClient:
        return CancelClient(spec.name, [])

    audit = InMemoryAuditLog()
    registry = _registry([_spec("cancelled"), _spec("next")], factory, audit)

    with pytest.raises(asyncio.CancelledError):
        await registry.complete(system="SYSTEM", turns=[])

    assert registry.status()[0].failures == 0
    assert audit.entries == []


# ------------------------------------------------------------------ 5. 全部失败
async def test_all_providers_failing_raises_with_every_name() -> None:
    specs = [_spec("alpha", priority=10), _spec("beta", priority=20)]
    factory = RecordingFactory({"alpha": [LLMError("boom-a")], "beta": [LLMError("boom-b")]})
    audit = InMemoryAuditLog()
    registry = _registry(specs, factory, audit)

    with pytest.raises(LLMError) as excinfo:
        await registry.complete(system="SYSTEM", turns=[])

    message = str(excinfo.value)
    assert "alpha: LLMError: boom-a" in message
    assert "beta: LLMError: boom-b" in message
    assert message.index("alpha") < message.index("beta")
    # 最后一个失败后没有“下一个”，不再写 failover
    assert audit.events() == ["llm.failover"]

    statuses = {status.name: status for status in registry.status()}
    assert statuses["alpha"].failures == 1
    assert statuses["beta"].failures == 1


async def test_error_summary_and_message_are_bounded() -> None:
    long_reason = "E" * 600
    specs = [_spec("long-a", priority=10), _spec("long-b", priority=20)]
    factory = RecordingFactory(
        {"long-a": [LLMError(long_reason)], "long-b": [LLMError(long_reason)]}
    )
    registry = _registry(specs, factory, InMemoryAuditLog())

    with pytest.raises(LLMError) as excinfo:
        await registry.complete(system="SYSTEM", turns=[])

    assert len(str(excinfo.value)) <= 500
    for status in registry.status():
        assert status.last_error is not None
        assert len(status.last_error) <= 200
        assert status.last_error.startswith("LLMError: ")


# ------------------------------------------------------------------ 6. 运行时切换
def test_activate_reorders_attempts_and_audits_switch() -> None:
    specs = [_spec("one", priority=10), _spec("two", priority=20)]
    audit = InMemoryAuditLog()
    registry = _registry(specs, RecordingFactory(), audit)

    assert registry.active_name == "one"
    assert registry.names() == ("one", "two")

    status = registry.activate("two")

    assert isinstance(status, ProviderStatus)
    assert status.name == "two"
    assert status.active is True
    assert registry.active_name == "two"
    assert registry.names() == ("two", "one")
    assert registry.status()[0].active is False

    entry = audit.entries[-1]
    assert entry.event == "llm.switch"
    assert entry.actor == "api"
    assert entry.extra == {"from": "one", "to": "two"}


def test_activate_unknown_provider_raises_and_keeps_active() -> None:
    registry = _registry([_spec("one")], RecordingFactory(), InMemoryAuditLog())

    with pytest.raises(ProviderConfigError) as excinfo:
        registry.activate("ghost")

    assert "ghost" in str(excinfo.value)
    assert registry.active_name == "one"


def test_constructor_active_parameter() -> None:
    specs = [_spec("one"), _spec("two")]
    audit = InMemoryAuditLog()

    assert _registry(specs, RecordingFactory(), audit, active="two").active_name == "two"
    assert _registry(specs, RecordingFactory(), audit, active="   ").active_name == "one"
    assert _registry(specs, RecordingFactory(), audit, active=None).active_name == "one"

    with pytest.raises(ProviderConfigError):
        _registry(specs, RecordingFactory(), audit, active="ghost")


async def test_complete_prefers_activated_provider() -> None:
    specs = [_spec("one"), _spec("two")]
    factory = RecordingFactory({"one": ["one-reply"], "two": ["two-reply"]})
    audit = InMemoryAuditLog()
    registry = _registry(specs, factory, audit)

    registry.activate("two")
    assert await registry.complete(system="SYSTEM", turns=[]) == "two-reply"

    assert factory.created == ["two"]
    assert audit.events() == ["llm.switch"]


def test_registry_requires_at_least_one_spec() -> None:
    with pytest.raises(ProviderConfigError):
        ProviderRegistry([], factory=RecordingFactory(), audit=InMemoryAuditLog())


def test_registry_rejects_duplicate_spec_names() -> None:
    with pytest.raises(ProviderConfigError):
        ProviderRegistry(
            [_spec("dup"), _spec("dup")],
            factory=RecordingFactory(),
            audit=InMemoryAuditLog(),
        )


# ------------------------------------------------------------------ 7. 关闭
async def test_aclose_closes_created_clients_only() -> None:
    specs = [_spec("used"), _spec("unused")]
    factory = RecordingFactory({"used": ["ok"], "unused": ["never"]})
    registry = _registry(specs, factory, InMemoryAuditLog())

    assert await registry.complete(system="SYSTEM", turns=[]) == "ok"
    assert factory.created == ["used"]

    await registry.aclose()

    assert factory.clients["used"].closed is True
    assert "unused" not in factory.clients


async def test_aclose_without_created_clients_is_noop() -> None:
    factory = RecordingFactory()
    registry = _registry([_spec("idle")], factory, InMemoryAuditLog())

    await registry.aclose()

    assert factory.created == []


async def test_aclose_swallows_close_errors_and_warns(
    caplog: pytest.LogCaptureFixture,
) -> None:
    class BrokenCloseClient(FakeClient):
        async def aclose(self) -> None:
            raise RuntimeError("close boom")

    def factory(spec: ProviderSpec) -> FakeClient:
        return BrokenCloseClient(spec.name, ["ok"])

    registry = _registry([_spec("dodgy")], factory, InMemoryAuditLog())
    assert await registry.complete(system="SYSTEM", turns=[]) == "ok"

    with caplog.at_level(logging.WARNING, logger="agent.providers"):
        await registry.aclose()  # 不得抛出

    warnings = [record for record in caplog.records if record.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert "dodgy" in warnings[0].getMessage()


async def test_aclose_tolerates_client_without_aclose() -> None:
    class MinimalClient:
        async def complete(self, *, system: str, turns: Sequence[ChatTurn]) -> str:
            return "ok"

    registry = _registry([_spec("minimal")], lambda spec: MinimalClient(), InMemoryAuditLog())

    assert await registry.complete(system="SYSTEM", turns=[]) == "ok"
    await registry.aclose()  # 没有 aclose 属性也不报错


# ------------------------------------------------------------------ 8. 懒创建
async def test_clients_are_created_lazily_and_reused() -> None:
    specs = [_spec("first"), _spec("second")]
    factory = RecordingFactory({"first": ["one", "two"], "second": ["never"]})
    registry = _registry(specs, factory, InMemoryAuditLog())

    assert factory.created == []

    assert await registry.complete(system="SYSTEM", turns=[]) == "one"
    assert factory.created == ["first"]

    assert await registry.complete(system="SYSTEM", turns=[]) == "two"
    assert factory.created == ["first"]


async def test_concurrent_first_calls_create_one_client() -> None:
    factory = RecordingFactory({"solo": ["ok"] * 5})
    registry = _registry([_spec("solo")], factory, InMemoryAuditLog())

    replies = await asyncio.gather(
        *(registry.complete(system="SYSTEM", turns=[]) for _ in range(5))
    )

    assert replies == ["ok"] * 5
    assert factory.created == ["solo"]


# ------------------------------------------------------------- 9. api_key 不泄漏
async def test_api_key_never_leaks_in_audit_or_error() -> None:
    specs = [
        _spec("leaky", priority=10, api_key=LEAK_KEY),
        _spec("dead", priority=20, api_key=LEAK_KEY),
    ]
    factory = RecordingFactory(
        {
            "leaky": [LLMError(f"boom with {LEAK_KEY}")],
            "dead": [LLMError(f"boom with {LEAK_KEY}")],
        }
    )
    audit = InMemoryAuditLog()
    registry = _registry(specs, factory, audit)

    with pytest.raises(LLMError) as excinfo:
        await registry.complete(system="SYSTEM", turns=[])

    message = str(excinfo.value)
    assert LEAK_KEY not in message
    assert "boom" in message
    assert "***" in message

    dumped = json.dumps([entry.to_dict() for entry in audit.entries], ensure_ascii=False)
    assert LEAK_KEY not in dumped

    for status in registry.status():
        assert LEAK_KEY not in (status.last_error or "")

    assert LEAK_KEY not in repr(specs[0])
    assert "***" in repr(specs[0])


async def test_plain_error_does_not_leak_key() -> None:
    specs = [_spec("plain", api_key=LEAK_KEY)]
    factory = RecordingFactory({"plain": [LLMError("boom")]})
    audit = InMemoryAuditLog()
    registry = _registry(specs, factory, audit)

    with pytest.raises(LLMError) as excinfo:
        await registry.complete(system="SYSTEM", turns=[])

    assert "boom" in str(excinfo.value)
    assert LEAK_KEY not in str(excinfo.value)
    dumped = json.dumps([entry.to_dict() for entry in audit.entries], ensure_ascii=False)
    assert LEAK_KEY not in dumped
