"""平台适配器实例注册表（AdapterManager）与配置 Schema 定义。

仅依赖 `core/` 内部协议，严禁依赖 `agent/`。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal, Protocol

from core.audit import AuditEntry, AuditSink
from core.channel import parse_umo

__all__ = [
    "AdapterHealth",
    "AdapterManager",
    "AdapterNotConfiguredError",
    "AdapterNotFoundError",
    "AdapterSendError",
    "ChannelAdapter",
    "ConfigFieldSchema",
]

FieldType = Literal["string", "integer", "number", "boolean", "select", "string_list"]


class AdapterNotFoundError(KeyError):
    """按 instance_id / umo 未找到对应适配器实例。"""


class AdapterSendError(RuntimeError):
    """适配器实例未运行或发送失败。"""


class AdapterNotConfiguredError(AdapterSendError):
    """适配器尚未完成必要凭据/目标配置，禁止启动。"""


@dataclass(frozen=True, slots=True)
class ConfigFieldSchema:
    """适配器或 Agent 对外声明的单个配置字段元数据（供桌面端动态渲染表单）。"""

    key: str
    label: str
    field_type: FieldType = "string"
    default: Any = None
    required: bool = False
    is_secret: bool = False
    description: str = ""
    options: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "label": self.label,
            "field_type": self.field_type,
            "default": self.default,
            "required": self.required,
            "is_secret": self.is_secret,
            "description": self.description,
            "options": list(self.options),
        }


@dataclass(frozen=True, slots=True)
class AdapterHealth:
    """适配器实例健康快照。"""

    instance_id: str
    channel: str
    running: bool
    healthy: bool
    detail: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "instance_id": self.instance_id,
            "channel": self.channel,
            "running": self.running,
            "healthy": self.healthy,
            "detail": self.detail,
        }


class ChannelAdapter(Protocol):
    """可挂入 AdapterManager 的统一平台适配器协议。"""

    @property
    def instance_id(self) -> str: ...

    @property
    def channel(self) -> str: ...

    async def start(self) -> None: ...

    async def stop(self) -> None: ...

    def health(self) -> AdapterHealth: ...

    async def send_to(self, target_id: str, text: str, *, target_type: str = "") -> None: ...

    def config_schema(self) -> tuple[ConfigFieldSchema, ...]: ...


class AdapterManager:
    """管理多平台适配器实例的启停、健康状态、配置 Schema 与按 UMO 主动发消息。"""

    def __init__(self, audit: AuditSink | None = None) -> None:
        self._adapters: dict[str, ChannelAdapter] = {}
        self._running: set[str] = set()
        self._audit = audit

    def register(self, adapter: ChannelAdapter) -> None:
        inst = adapter.instance_id.strip()
        if not inst or ":" in inst:
            raise ValueError(f"非法 instance_id: {adapter.instance_id!r}")
        if inst in self._adapters:
            raise ValueError(f"适配器实例已存在: {inst}")
        self._adapters[inst] = adapter

    def unregister(self, instance_id: str) -> None:
        self._adapters.pop(instance_id, None)
        self._running.discard(instance_id)

    def get(self, instance_id: str) -> ChannelAdapter | None:
        return self._adapters.get(instance_id)

    def list_ids(self) -> list[str]:
        return list(self._adapters.keys())

    def is_running(self, instance_id: str) -> bool:
        return instance_id in self._running

    async def start_adapter(self, instance_id: str, *, record_audit: bool = True) -> None:
        adapter = self._require(instance_id)
        if instance_id in self._running:
            return
        await adapter.start()
        self._running.add(instance_id)
        if record_audit:
            self._write_audit(
                event="adapter.start",
                target=instance_id,
                summary=f"启动实例 {instance_id} ({adapter.channel})",
            )

    async def stop_adapter(self, instance_id: str, *, record_audit: bool = True) -> None:
        adapter = self._require(instance_id)
        if instance_id not in self._running:
            return
        await adapter.stop()
        self._running.discard(instance_id)
        if record_audit:
            self._write_audit(
                event="adapter.stop",
                target=instance_id,
                summary=f"停止实例 {instance_id} ({adapter.channel})",
            )

    async def start_all(self, *, record_audit: bool = True) -> None:
        for inst in list(self._adapters.keys()):
            await self.start_adapter(inst, record_audit=record_audit)

    async def stop_all(self, *, record_audit: bool = True) -> None:
        for inst in list(self._running):
            await self.stop_adapter(inst, record_audit=record_audit)

    def health_report(self) -> list[AdapterHealth]:
        return [adapter.health() for adapter in self._adapters.values()]

    def config_schemas(self) -> dict[str, list[dict[str, Any]]]:
        return {
            inst: [field.to_dict() for field in adapter.config_schema()]
            for inst, adapter in self._adapters.items()
        }

    async def send_by_umo(self, umo: str, text: str) -> None:
        """按 UMO 路由并主动发送消息；未注册或未运行会显式报错。"""
        instance_id, target_type, target_id = parse_umo(umo)
        adapter = self._require(instance_id)
        if instance_id not in self._running:
            raise AdapterSendError(f"适配器实例未运行: {instance_id}")
        try:
            await adapter.send_to(target_id, text, target_type=target_type)
        except Exception as exc:
            self._write_audit(
                event="adapter.send_failed",
                target=umo,
                summary=f"发送到 {umo} 失败: {exc.__class__.__name__}",
                result="error",
            )
            raise AdapterSendError(f"发送到 {umo} 失败: {exc}") from exc
        self._write_audit(
            event="adapter.send",
            target=umo,
            summary=f"已发送至 {umo} ({len(text)} 字)",
        )

    def _require(self, instance_id: str) -> ChannelAdapter:
        adapter = self._adapters.get(instance_id)
        if adapter is None:
            raise AdapterNotFoundError(f"未注册的适配器实例: {instance_id}")
        return adapter

    def _write_audit(self, *, event: str, target: str, summary: str, result: str = "ok") -> None:
        if self._audit is None:
            return
        self._audit.write(
            AuditEntry(
                event=event,
                actor="adapter_manager",
                target=target,
                summary=summary,
                result=result,
            )
        )
