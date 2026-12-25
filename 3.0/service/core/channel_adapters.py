"""现有平台运行时到 `AdapterManager` 的轻量挂载包装（阶段 2）。

不修改各平台底层连接逻辑，严禁依赖 `agent/`；仅通过 `core.adapters` 协议衔接。
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from core.adapters import (
    AdapterHealth,
    AdapterManager,
    AdapterNotConfiguredError,
    ConfigFieldSchema,
)
from core.audit import AuditSink

__all__ = [
    "QQ_CONFIG_SCHEMA",
    "WECHAT_CONFIG_SCHEMA",
    "WECOM_CONFIG_SCHEMA",
    "XIANYU_CONFIG_SCHEMA",
    "ManagedChannelAdapter",
    "build_default_adapter_manager",
]

XIANYU_CONFIG_SCHEMA: tuple[ConfigFieldSchema, ...] = (
    ConfigFieldSchema(
        key="XIANYU_BACKEND",
        label="闲鱼后端模式",
        field_type="select",
        default="mock",
        options=("mock", "pyxianyu"),
        description="默认 mock 无需登录态；真实账号切换为 pyxianyu",
    ),
    ConfigFieldSchema(
        key="XIANYU_COOKIE",
        label="闲鱼 Cookie",
        field_type="string",
        is_secret=True,
        description="仅经 Electron safeStorage 加密保存并注入环境变量",
    ),
)

QQ_CONFIG_SCHEMA: tuple[ConfigFieldSchema, ...] = (
    ConfigFieldSchema(
        key="QQ_BOT_APPID",
        label="QQ Bot AppID",
        field_type="string",
        is_secret=True,
    ),
    ConfigFieldSchema(
        key="QQ_BOT_SECRET",
        label="QQ Bot AppSecret",
        field_type="string",
        is_secret=True,
    ),
    ConfigFieldSchema(
        key="QQ_TARGET_GROUP_OPENID",
        label="目标群 OpenID",
        field_type="string",
    ),
    ConfigFieldSchema(
        key="QQ_WS_ENABLED",
        label="启用 WebSocket 网关",
        field_type="boolean",
        default=False,
    ),
)

WECOM_CONFIG_SCHEMA: tuple[ConfigFieldSchema, ...] = (
    ConfigFieldSchema(
        key="WECOM_BOT_ID",
        label="企业微信机器人 ID",
        field_type="string",
        is_secret=True,
    ),
    ConfigFieldSchema(
        key="WECOM_BOT_SECRET",
        label="企业微信机器人 Secret",
        field_type="string",
        is_secret=True,
    ),
    ConfigFieldSchema(
        key="WECOM_WEBHOOK_URL",
        label="群机器人 Webhook",
        field_type="string",
        is_secret=True,
    ),
)

WECHAT_CONFIG_SCHEMA: tuple[ConfigFieldSchema, ...] = (
    ConfigFieldSchema(
        key="WECHAT_NOTIFY_TARGETS",
        label="发送白名单目标",
        field_type="string_list",
        is_secret=True,
        description="仅允许 room:<群名或ID> 或 contact:<昵称/别名/ID>",
    ),
    ConfigFieldSchema(
        key="WECHAT_ADMIN_USER_IDS",
        label="管理员 Sender ID",
        field_type="string_list",
        is_secret=True,
    ),
    ConfigFieldSchema(
        key="WECHAT_ALLOW_ALL_MEMBERS",
        label="允许白名单会话全员指令",
        field_type="boolean",
        default=False,
    ),
)

SendFn = Callable[[str, str, str], Awaitable[None]]
LifecycleFn = Callable[[], Awaitable[None]]
HealthFn = Callable[[bool], AdapterHealth]


class ManagedChannelAdapter:
    """将任意现有平台运行时包装为满足 `ChannelAdapter` 的受控实例。"""

    def __init__(
        self,
        *,
        instance_id: str,
        channel: str,
        schema: tuple[ConfigFieldSchema, ...],
        configured: bool = False,
        send_fn: SendFn | None = None,
        start_fn: LifecycleFn | None = None,
        stop_fn: LifecycleFn | None = None,
        health_fn: HealthFn | None = None,
    ) -> None:
        self._instance_id = instance_id
        self._channel = channel
        self._schema = schema
        self._configured = configured
        self._running = False
        self._send_fn = send_fn
        self._start_fn = start_fn
        self._stop_fn = stop_fn
        self._health_fn = health_fn

    @property
    def instance_id(self) -> str:
        return self._instance_id

    @property
    def channel(self) -> str:
        return self._channel

    async def start(self) -> None:
        if not self._configured:
            raise AdapterNotConfiguredError(
                f"适配器 {self._instance_id} 尚未配置完成，无法启动"
            )
        if self._start_fn is not None:
            await self._start_fn()
        self._running = True

    async def stop(self) -> None:
        if self._stop_fn is not None:
            await self._stop_fn()
        self._running = False

    def health(self) -> AdapterHealth:
        if self._health_fn is not None:
            return self._health_fn(self._running)
        if not self._configured:
            return AdapterHealth(
                instance_id=self._instance_id,
                channel=self._channel,
                running=self._running,
                healthy=False,
                detail="not_configured",
            )
        return AdapterHealth(
            instance_id=self._instance_id,
            channel=self._channel,
            running=self._running,
            healthy=self._running,
            detail="ok" if self._running else "stopped",
        )

    async def send_to(self, target_id: str, text: str, *, target_type: str = "") -> None:
        if self._send_fn is None:
            raise RuntimeError(f"适配器 {self._instance_id} 未绑定出站发送函数")
        await self._send_fn(target_id, text, target_type)

    def config_schema(self) -> tuple[ConfigFieldSchema, ...]:
        return self._schema


def build_default_adapter_manager(
    *,
    audit: AuditSink | None = None,
    xianyu_backend: str = "mock",
    xianyu_send: SendFn | None = None,
    xianyu_start: LifecycleFn | None = None,
    xianyu_stop: LifecycleFn | None = None,
    qq_configured: bool = False,
    qq_send: SendFn | None = None,
    qq_start: LifecycleFn | None = None,
    qq_stop: LifecycleFn | None = None,
    wecom_configured: bool = False,
    wecom_send: SendFn | None = None,
    wecom_start: LifecycleFn | None = None,
    wecom_stop: LifecycleFn | None = None,
    wechat_configured: bool = False,
    wechat_send: SendFn | None = None,
    wechat_start: LifecycleFn | None = None,
    wechat_stop: LifecycleFn | None = None,
) -> AdapterManager:
    """将 4 个标准平台实例统一挂入 `AdapterManager`。

    QQ webhook 与企业微信 HTTP 回调路由已通过 `UnifiedPipeline` 门禁受启停控制；
    未绑定 `*_start` 时 health detail 标注 `inbound=webhook`，表示入站为 HTTP 回调。
    """

    def _webhook_health(
        instance_id: str, channel: str, configured: bool, has_start: bool
    ) -> HealthFn | None:
        if not configured or has_start:
            return None

        def _health(running: bool) -> AdapterHealth:
            return AdapterHealth(
                instance_id=instance_id,
                channel=channel,
                running=running,
                healthy=running,
                detail="inbound=webhook" if running else "stopped",
            )

        return _health

    mgr = AdapterManager(audit=audit)
    mgr.register(
        ManagedChannelAdapter(
            instance_id="xianyu_default",
            channel="xianyu",
            schema=XIANYU_CONFIG_SCHEMA,
            configured=True,
            send_fn=xianyu_send,
            start_fn=xianyu_start,
            stop_fn=xianyu_stop,
            health_fn=lambda running: AdapterHealth(
                instance_id="xianyu_default",
                channel="xianyu",
                running=running,
                healthy=running,
                detail=f"backend={xianyu_backend}",
            ),
        )
    )
    mgr.register(
        ManagedChannelAdapter(
            instance_id="qq_default",
            channel="qq",
            schema=QQ_CONFIG_SCHEMA,
            configured=qq_configured,
            send_fn=qq_send,
            start_fn=qq_start,
            stop_fn=qq_stop,
            health_fn=_webhook_health("qq_default", "qq", qq_configured, qq_start is not None),
        )
    )
    mgr.register(
        ManagedChannelAdapter(
            instance_id="wecom_default",
            channel="wecom",
            schema=WECOM_CONFIG_SCHEMA,
            configured=wecom_configured,
            send_fn=wecom_send,
            start_fn=wecom_start,
            stop_fn=wecom_stop,
            health_fn=_webhook_health(
                "wecom_default", "wecom", wecom_configured, wecom_start is not None
            ),
        )
    )
    mgr.register(
        ManagedChannelAdapter(
            instance_id="wechat_default",
            channel="wechat",
            schema=WECHAT_CONFIG_SCHEMA,
            configured=wechat_configured,
            send_fn=wechat_send,
            start_fn=wechat_start,
            stop_fn=wechat_stop,
        )
    )
    return mgr
