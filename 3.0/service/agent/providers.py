"""多供应商 LLM 注册表：按优先级故障转移 + 运行时切换。

设计要点：
- 供应商配置来自 `Settings.llm_providers_json`（多供应商）或 `LLM_API_KEY`（单供应商模式）；
- 客户端懒创建：只有真正被调用的供应商才实例化，避免启动阶段建立多余连接；
- `complete()` 按 `names()` 顺序（当前激活在首位）逐个尝试，失败即换下一个并落审计；
- 切换不改写配置，只改运行时 active，审计事件 `llm.switch`；
- api_key 一律用 SecretStr 承载：不进日志、异常消息、审计 extra 与 repr；
  失败摘要额外做密钥替换与长度截断，防御第三方异常把请求细节带出来。
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from pydantic import SecretStr

from agent.llm import ChatTurn, LLMClient, LLMError, LLMToolsUnsupportedError, ToolCompletion
from config import ConfigError, Settings
from core.audit import AuditEntry, AuditSink

__all__ = [
    "ClientFactory",
    "ProviderConfigError",
    "ProviderRegistry",
    "ProviderSpec",
    "ProviderStatus",
    "RoleRoutedLLMClient",
    "load_provider_specs",
]

logger = logging.getLogger(__name__)

_SINGLE_PROVIDER_NAME = "default"
_DEFAULT_PRIORITY = 100
# 失败摘要上限：审计与 status 里都只留一行短摘要
_MAX_ERROR_CHARS = 200
# 全部失败时异常消息上限
_MAX_COMPLETE_ERROR_CHARS = 500


class ProviderConfigError(ConfigError):
    """多供应商配置非法：结构、字段类型、name 冲突或没有可用供应商。"""


@dataclass(frozen=True, slots=True)
class ProviderSpec:
    """一个 OpenAI 兼容供应商的静态配置；api_key 用 SecretStr 承载，禁止外泄。"""

    name: str
    base_url: str
    model: str
    api_key: SecretStr
    extra_body: Mapping[str, Any] = field(default_factory=dict)
    priority: int = 100
    # 能力角色（如 chat_fast / chat_agent / vision）；空元组表示通用，适配全部角色
    roles: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ProviderStatus:
    """某个供应商的运行态快照（供 `/api/llm/providers` 展示）。"""

    name: str
    model: str
    active: bool
    failures: int
    last_error: str | None
    roles: tuple[str, ...] = ()


ClientFactory = Callable[[ProviderSpec], LLMClient]


def _providers_json_text(settings: Settings) -> str:
    """多供应商配置文本：优先 `LLM_PROVIDERS_JSON`，兼容更短的 `LLM_PROVIDERS`。"""
    primary = settings.llm_providers_json.strip()
    if primary:
        return primary
    return settings.llm_providers.strip()


def load_provider_specs(
    settings: Settings, *, env: Mapping[str, str] | None = None
) -> list[ProviderSpec]:
    """按 Settings 解析供应商列表（单供应商模式或多供应商模式）。

    Args:
        settings: 运行配置。
        env: 读取 `api_key_env` 指向的环境变量来源；缺省用 `os.environ`。

    Returns:
        按 `(priority, name)` 升序排列的供应商列表，至少一项。

    Raises:
        ConfigError: 单供应商模式缺 key（文案沿用 `Settings.require_llm`）。
        ProviderConfigError: 多供应商 JSON 非法、缺必填字段、name 重复等。
    """
    environment: Mapping[str, str] = os.environ if env is None else env
    providers_json = _providers_json_text(settings)

    if not providers_json:
        # 单供应商模式：先校验，错误文案保持 config.require_llm 的原样
        settings.require_llm()
        return [
            ProviderSpec(
                name=_SINGLE_PROVIDER_NAME,
                base_url=settings.llm_base_url,
                model=settings.llm_model,
                api_key=settings.llm_api_key,
                extra_body=_extra_body_object(
                    _parse_extra_json(settings.llm_extra_body, source="LLM_EXTRA_BODY"),
                    source="LLM_EXTRA_BODY",
                ),
                priority=0,
            )
        ]

    specs: list[ProviderSpec] = []
    seen: set[str] = set()
    for position, item in enumerate(_parse_providers_json(providers_json), start=1):
        name = _required_text(item, "name", position=position)
        base_url = _required_text(item, "base_url", position=position)
        model = _required_text(item, "model", position=position)

        if item.get("enabled", True) is False:
            continue

        extra_body = _item_extra_body(item, position=position)
        priority = _item_priority(item, position=position)
        roles = _item_roles(item, position=position)

        api_key = _item_api_key(item, position=position, settings=settings, env=environment)
        if api_key is None:
            _warn_skipped(name, item)
            continue

        if name in seen:
            raise ProviderConfigError(f"LLM_PROVIDERS 中供应商 name 重复: {name}")
        seen.add(name)

        specs.append(
            ProviderSpec(
                name=name,
                base_url=base_url,
                model=model,
                api_key=api_key,
                extra_body=extra_body,
                priority=priority,
                roles=roles,
            )
        )

    if not specs:
        raise ProviderConfigError(
            "没有可用的 LLM 供应商（检查 LLM_PROVIDERS 与对应 API key 环境变量）"
        )

    specs.sort(key=lambda spec: (spec.priority, spec.name))
    return specs


class ProviderRegistry:
    """多供应商注册表，本身实现 `LLMClient` 协议（可当作 llm 直接注入管线）。"""

    def __init__(
        self,
        specs: Sequence[ProviderSpec],
        *,
        factory: ClientFactory,
        audit: AuditSink,
        active: str | None = None,
    ) -> None:
        if not specs:
            raise ProviderConfigError("ProviderRegistry 至少需要一个 LLM 供应商")

        ordered: dict[str, ProviderSpec] = {}
        for spec in specs:
            if spec.name in ordered:
                raise ProviderConfigError(f"供应商 name 重复: {spec.name}")
            ordered[spec.name] = spec

        self._specs = ordered
        self._factory = factory
        self._audit = audit
        self._failures: dict[str, int] = dict.fromkeys(ordered, 0)
        self._last_error: dict[str, str | None] = {name: None for name in ordered}
        self._clients: dict[str, LLMClient] = {}
        # 懒创建客户端：并发首调用只能有一个 factory 生效
        self._lock = asyncio.Lock()
        self._active = _resolve_active_name(ordered, active)

    # ------------------------------------------------------------------ 查询
    @property
    def active_name(self) -> str:
        """当前激活的供应商名。"""
        return self._active

    def names(self) -> tuple[str, ...]:
        """尝试顺序：当前 active 在首位，其余按 specs 顺序。"""
        return (self._active, *(name for name in self._specs if name != self._active))

    def names_for_role(self, role: str) -> tuple[str, ...]:
        """按能力角色计算尝试顺序：显式匹配该角色优先，其次通用项，均无则回退全部。"""
        target = role.strip().lower()
        base = self.names()
        if not target:
            return base
        explicit = [n for n in base if target in self._specs[n].roles]
        generic = [n for n in base if not self._specs[n].roles]
        ordered = (*explicit, *generic)
        return ordered if ordered else base

    def for_role(self, role: str) -> RoleRoutedLLMClient:
        """返回按能力角色动态路由的 `LLMClient` 视图（共享锁、计数与 failover 审计）。"""
        return RoleRoutedLLMClient(self, role)

    def status(self) -> list[ProviderStatus]:
        """按 specs 顺序返回每个供应商的运行态。"""
        return [self._status_of(name) for name in self._specs]

    async def test_provider(self, name: str) -> tuple[bool, int, str]:
        """对指定供应商发起一次最小连通性请求，返回脱敏后的结果与耗时。"""
        key = name.strip()
        if key not in self._specs:
            raise ProviderConfigError(f"未知的 LLM 供应商: {name}")
        spec = self._specs[key]
        started = time.perf_counter()
        try:
            await self._call(
                key,
                system="Reply OK only.",
                turns=[ChatTurn(role="user", content="ping")],
            )
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            latency_ms = int((time.perf_counter() - started) * 1000)
            return False, latency_ms, _summarize_error(exc, spec.api_key)
        latency_ms = int((time.perf_counter() - started) * 1000)
        return True, latency_ms, "连接成功"

    # ------------------------------------------------------------------ 切换
    def activate(self, name: str) -> ProviderStatus:
        """运行时切换激活供应商；未知名字抛 ProviderConfigError。"""
        key = name.strip()
        if key not in self._specs:
            raise ProviderConfigError(f"未知的 LLM 供应商: {name}")
        previous = self._active
        self._active = key
        self._audit.write(
            AuditEntry(
                event="llm.switch",
                actor="api",
                extra={"from": previous, "to": key},
            )
        )
        return self._status_of(key)

    # ------------------------------------------------------------------ 调用
    async def complete(self, *, system: str, turns: Sequence[ChatTurn]) -> str:
        """按尝试顺序逐个供应商调用；第一个成功即返回，全部失败抛 LLMError。"""
        return await self._complete_with_order(self.names(), system=system, turns=turns)

    async def _complete_with_order(
        self, order: Sequence[str], *, system: str, turns: Sequence[ChatTurn]
    ) -> str:
        failures: list[str] = []
        for index, name in enumerate(order):
            try:
                return await self._call(name, system=system, turns=turns)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                summary = _summarize_error(exc, self._specs[name].api_key)
                self._failures[name] += 1
                self._last_error[name] = summary
                failures.append(f"{name}: {summary}")
                next_name = order[index + 1] if index + 1 < len(order) else None
                if next_name is not None:
                    self._audit.write(
                        AuditEntry(
                            event="llm.failover",
                            actor="llm",
                            summary=f"{name} -> {next_name}",
                            result="failed",
                            extra={"from": name, "to": next_name, "error": summary},
                        )
                    )
        raise LLMError("; ".join(failures)[:_MAX_COMPLETE_ERROR_CHARS])

    async def complete_with_tools(
        self,
        *,
        system: str,
        messages: Sequence[Mapping[str, Any]],
        tools: Sequence[Mapping[str, Any]],
    ) -> ToolCompletion:
        """按尝试顺序逐个供应商发起原生 `tools` 推理；全部不支持则抛 `LLMToolsUnsupportedError`。"""
        return await self._complete_with_tools_with_order(
            self.names(), system=system, messages=messages, tools=tools
        )

    async def _complete_with_tools_with_order(
        self,
        order: Sequence[str],
        *,
        system: str,
        messages: Sequence[Mapping[str, Any]],
        tools: Sequence[Mapping[str, Any]],
    ) -> ToolCompletion:
        failures: list[str] = []
        unsupported_count = 0
        for index, name in enumerate(order):
            try:
                client = await self._client_for(name)
                fn = getattr(client, "complete_with_tools", None)
                if not callable(fn):
                    raise LLMToolsUnsupportedError(f"供应商 {name} 未实现原生 tools 协议")
                result: ToolCompletion = await fn(
                    system=system, messages=messages, tools=tools
                )
                self._last_error[name] = None
                return result
            except asyncio.CancelledError:
                raise
            except LLMToolsUnsupportedError as exc:
                unsupported_count += 1
                summary = _summarize_error(exc, self._specs[name].api_key)
                self._failures[name] += 1
                self._last_error[name] = summary
                failures.append(f"{name}: {summary}")
                next_name = order[index + 1] if index + 1 < len(order) else None
                if next_name is not None:
                    self._audit.write(
                        AuditEntry(
                            event="llm.failover",
                            actor="llm",
                            summary=f"{name} -> {next_name}",
                            result="failed",
                            extra={"from": name, "to": next_name, "error": summary},
                        )
                    )
            except Exception as exc:
                summary = _summarize_error(exc, self._specs[name].api_key)
                self._failures[name] += 1
                self._last_error[name] = summary
                failures.append(f"{name}: {summary}")
                next_name = order[index + 1] if index + 1 < len(order) else None
                if next_name is not None:
                    self._audit.write(
                        AuditEntry(
                            event="llm.failover",
                            actor="llm",
                            summary=f"{name} -> {next_name}",
                            result="failed",
                            extra={"from": name, "to": next_name, "error": summary},
                        )
                    )
        detail = "; ".join(failures)[:_MAX_COMPLETE_ERROR_CHARS]
        if unsupported_count == len(order):
            raise LLMToolsUnsupportedError(detail)
        raise LLMError(detail)

    async def aclose(self) -> None:
        """关闭已创建的客户端；关连接失败只告警，不影响服务退出。"""
        clients = list(self._clients.items())
        self._clients.clear()
        for name, client in clients:
            closer = getattr(client, "aclose", None)
            if closer is None or not callable(closer):
                continue
            try:
                await closer()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning(
                    "关闭 LLM 供应商 %s 的连接失败: %s",
                    name,
                    _summarize_error(exc, self._specs[name].api_key),
                )

    # ------------------------------------------------------------------ 内部
    async def _call(self, name: str, *, system: str, turns: Sequence[ChatTurn]) -> str:
        client = await self._client_for(name)
        text = await client.complete(system=system, turns=turns)
        self._last_error[name] = None
        return text

    async def _client_for(self, name: str) -> LLMClient:
        client = self._clients.get(name)
        if client is not None:
            return client
        async with self._lock:
            client = self._clients.get(name)
            if client is not None:
                return client
            created = self._factory(self._specs[name])
            self._clients[name] = created
            return created

    def _status_of(self, name: str) -> ProviderStatus:
        spec = self._specs[name]
        return ProviderStatus(
            name=spec.name,
            model=spec.model,
            active=name == self._active,
            failures=self._failures[name],
            last_error=self._last_error[name],
            roles=spec.roles,
        )


class RoleRoutedLLMClient:
    """按能力角色动态路由到 `ProviderRegistry` 对应子池的客户端视图。"""

    def __init__(self, registry: ProviderRegistry, role: str) -> None:
        self._registry = registry
        self._role = role.strip().lower()

    @property
    def role(self) -> str:
        return self._role

    async def complete(self, *, system: str, turns: Sequence[ChatTurn]) -> str:
        order = self._registry.names_for_role(self._role)
        return await self._registry._complete_with_order(
            order, system=system, turns=turns
        )

    async def complete_with_tools(
        self,
        *,
        system: str,
        messages: Sequence[Mapping[str, Any]],
        tools: Sequence[Mapping[str, Any]],
    ) -> ToolCompletion:
        order = self._registry.names_for_role(self._role)
        return await self._registry._complete_with_tools_with_order(
            order, system=system, messages=messages, tools=tools
        )


# ---------------------------------------------------------------------- 解析
def _resolve_active_name(specs: Mapping[str, ProviderSpec], active: str | None) -> str:
    """active 为空取第一项；指定了但不存在则抛 ProviderConfigError。"""
    if active is None or not active.strip():
        return next(iter(specs))
    key = active.strip()
    if key not in specs:
        raise ProviderConfigError(f"未知的 LLM 供应商: {active}")
    return key


def _parse_providers_json(raw: str) -> list[Mapping[str, Any]]:
    try:
        data: object = json.loads(raw)
    except ValueError as exc:
        raise ProviderConfigError(f"LLM_PROVIDERS 不是合法 JSON: {exc}") from exc
    if not isinstance(data, list):
        raise ProviderConfigError("LLM_PROVIDERS 必须是 JSON 数组")

    items: list[Mapping[str, Any]] = []
    for position, item in enumerate(data, start=1):
        if not isinstance(item, dict):
            raise ProviderConfigError(f"LLM_PROVIDERS 第 {position} 项必须是 JSON 对象")
        items.append(item)
    return items


def _parse_extra_json(raw: str, *, source: str) -> object:
    """把 JSON 字符串解析成对象；空串视为“没有私有字段”。"""
    if not raw.strip():
        return {}
    try:
        return json.loads(raw)
    except ValueError as exc:
        raise ProviderConfigError(f"{source} 不是合法 JSON: {exc}") from exc


def _extra_body_object(value: object, *, source: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ProviderConfigError(f"{source} 必须是 JSON 对象")
    return {str(key): field_value for key, field_value in value.items()}


def _required_text(item: Mapping[str, Any], field_name: str, *, position: int) -> str:
    value = item.get(field_name)
    if not isinstance(value, str) or not value.strip():
        raise ProviderConfigError(
            f"LLM_PROVIDERS 第 {position} 项缺少必需的 {field_name}（必须是非空字符串）"
        )
    return value.strip()


def _item_extra_body(item: Mapping[str, Any], *, position: int) -> dict[str, Any]:
    raw = item.get("extra_body")
    if raw is None:
        return {}
    return _extra_body_object(raw, source=f"LLM_PROVIDERS 第 {position} 项 extra_body")


def _item_priority(item: Mapping[str, Any], *, position: int) -> int:
    raw = item.get("priority", _DEFAULT_PRIORITY)
    # bool 是 int 的子类，必须显式排除（true/false 不是合法优先级）
    if isinstance(raw, bool) or not isinstance(raw, int):
        raise ProviderConfigError(f"LLM_PROVIDERS 第 {position} 项 priority 必须是整数")
    return raw


def _item_roles(item: Mapping[str, Any], *, position: int) -> tuple[str, ...]:
    raw = item.get("roles")
    if raw is None:
        return ()
    if not isinstance(raw, list) or not all(isinstance(r, str) for r in raw):
        raise ProviderConfigError(
            f"LLM_PROVIDERS 第 {position} 项 roles 必须是字符串数组"
        )
    deduped: list[str] = []
    for role in raw:
        norm = role.strip().lower()
        if norm and norm not in deduped:
            deduped.append(norm)
    return tuple(deduped)


def _item_api_key(
    item: Mapping[str, Any],
    *,
    position: int,
    settings: Settings,
    env: Mapping[str, str],
) -> SecretStr | None:
    """api_key_env 优先（strip 后非空才认），否则回退 settings.llm_api_key；都没有返回 None。"""
    raw_env = item.get("api_key_env")
    if raw_env is not None and not isinstance(raw_env, str):
        raise ProviderConfigError(f"LLM_PROVIDERS 第 {position} 项 api_key_env 必须是字符串")
    if isinstance(raw_env, str) and raw_env.strip():
        value = env.get(raw_env.strip())
        if value is not None and value.strip():
            return SecretStr(value.strip())

    fallback = settings.llm_api_key.get_secret_value()
    if fallback.strip():
        return settings.llm_api_key
    return None


def _warn_skipped(name: str, item: Mapping[str, Any]) -> None:
    """缺 key 的供应商被跳过：只报 provider name 与变量名，绝不报 key。"""
    raw_env = item.get("api_key_env")
    if isinstance(raw_env, str) and raw_env.strip():
        logger.warning(
            "LLM 供应商 %s 已跳过：环境变量 %s 未设置或为空，且 LLM_API_KEY 未配置",
            name,
            raw_env.strip(),
        )
        return
    logger.warning("LLM 供应商 %s 已跳过：未配置 api_key_env，且 LLM_API_KEY 未配置", name)


def _summarize_error(exc: BaseException, api_key: SecretStr) -> str:
    """异常转单行摘要：压缩空白、抹掉 api_key、截断到 200 字符。"""
    summary = " ".join(f"{type(exc).__name__}: {exc}".split())
    secret = api_key.get_secret_value()
    if secret:
        summary = summary.replace(secret, "***")
    return summary[:_MAX_ERROR_CHARS]
