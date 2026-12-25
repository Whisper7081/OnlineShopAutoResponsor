"""Star-lite 轻量插件与 Pipeline Hook 注册表。

仅依赖 `core/` 内部协议，严禁依赖 `agent/`。
安全约束：
- 插件 `after_reply` 装饰结果在 `UnifiedPipeline` 中仍强制经过 `guard_check` 后置护栏；
- 单插件异常一律隔离并写 `plugin.error` 审计，绝不拖垮主链路。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

from core.audit import AuditEntry, AuditSink
from core.channel import ChannelEvent

__all__ = [
    "PipelinePlugin",
    "PluginMeta",
    "PluginRegistry",
]


@dataclass(frozen=True, slots=True)
class PluginMeta:
    """插件元信息。"""

    plugin_id: str
    name: str
    version: str = "1.0.0"
    description: str = ""


class PipelinePlugin(Protocol):
    """可挂入 `UnifiedPipeline` 的轻量插件协议。"""

    @property
    def meta(self) -> PluginMeta: ...

    async def before_event(self, event: ChannelEvent) -> ChannelEvent | None: ...

    async def after_reply(self, event: ChannelEvent, reply: str) -> str: ...


@dataclass(slots=True)
class _PluginEntry:
    plugin: PipelinePlugin
    enabled: bool = True


class PluginRegistry:
    """插件注册、热启停与 Hook 调度表。"""

    def __init__(self, *, audit: AuditSink | None = None) -> None:
        self._audit = audit
        self._entries: dict[str, _PluginEntry] = {}

    def register(self, plugin: PipelinePlugin, *, enabled: bool = True) -> None:
        pid = plugin.meta.plugin_id.strip()
        if not pid:
            raise ValueError("plugin_id 不能为空")
        if pid in self._entries:
            raise ValueError(f"插件已存在: {pid}")
        self._entries[pid] = _PluginEntry(plugin=plugin, enabled=enabled)

    def enable(self, plugin_id: str) -> dict[str, Any]:
        return self._set_enabled(plugin_id, True)

    def disable(self, plugin_id: str) -> dict[str, Any]:
        return self._set_enabled(plugin_id, False)

    def _set_enabled(self, plugin_id: str, enabled: bool) -> dict[str, Any]:
        entry = self._entries.get(plugin_id)
        if entry is None:
            raise KeyError(f"未注册的插件: {plugin_id}")
        entry.enabled = enabled
        if self._audit is not None:
            self._audit.write(
                AuditEntry(
                    event="plugin.toggle",
                    actor="plugin_registry",
                    target=plugin_id,
                    summary=f"插件 {plugin_id} {'已启用' if enabled else '已停用'}",
                )
            )
        return self._to_dict(entry)

    def list_plugins(self) -> list[dict[str, Any]]:
        return [self._to_dict(entry) for entry in self._entries.values()]

    async def run_before_event(
        self, event: ChannelEvent
    ) -> tuple[ChannelEvent | None, str | None]:
        """顺序执行已启用插件的 `before_event`；返回 `(None, plugin_id)` 表示拦截。"""
        current = event
        for pid, entry in self._entries.items():
            if not entry.enabled:
                continue
            try:
                updated = await entry.plugin.before_event(current)
            except Exception as exc:
                self._write_error(pid, "before_event", exc)
                continue
            if updated is None:
                return None, pid
            current = updated
        return current, None

    async def run_after_reply(self, event: ChannelEvent, reply: str) -> str:
        """顺序执行已启用插件的 `after_reply` 装饰。"""
        current = reply
        for pid, entry in self._entries.items():
            if not entry.enabled:
                continue
            try:
                current = await entry.plugin.after_reply(event, current)
            except Exception as exc:
                self._write_error(pid, "after_reply", exc)
                continue
        return current

    def _write_error(self, plugin_id: str, hook: str, exc: BaseException) -> None:
        if self._audit is None:
            return
        self._audit.write(
            AuditEntry(
                event="plugin.error",
                actor="plugin_registry",
                target=plugin_id,
                summary=f"{hook} 异常: {exc.__class__.__name__}",
                result="error",
            )
        )

    @staticmethod
    def _to_dict(entry: _PluginEntry) -> dict[str, Any]:
        meta = entry.plugin.meta
        return {
            "plugin_id": meta.plugin_id,
            "name": meta.name,
            "version": meta.version,
            "description": meta.description,
            "enabled": entry.enabled,
        }
