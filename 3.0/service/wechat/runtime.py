"""个人微信运行时装配。"""

from __future__ import annotations

from dataclasses import dataclass

import httpx

from config import ConfigError, Settings
from core.audit import AuditSink
from core.channel import WECHAT_PROFILE
from core.dispatcher import CommandDispatcher, HumanReplySender
from session.machine import SessionMachine
from wechat.bridge import (
    WechatBridge,
    WechatBridgeClient,
    WechatBridgeStatus,
    WechatLogoutResult,
)
from wechat.notify import WechatNotifier
from wechat.targets import WechatTarget, parse_wechat_targets


@dataclass(slots=True)
class WechatRuntime:
    client: WechatBridge
    notifier: WechatNotifier | None
    targets: tuple[WechatTarget, ...]
    dispatcher: CommandDispatcher | None = None

    async def aclose(self) -> None:
        await self.client.aclose()

    async def status(self) -> WechatBridgeStatus:
        return await self.client.status()

    async def logout(self) -> WechatLogoutResult:
        return await self.client.logout()

    @property
    def commands_ready(self) -> bool:
        return self.dispatcher is not None and (
            self.dispatcher.allow_all_members or self.dispatcher.admin_count > 0
        )


def build_wechat_runtime(
    settings: Settings,
    *,
    audit: AuditSink,
    machine: SessionMachine | None = None,
    human_sender: HumanReplySender | None = None,
    client: WechatBridge | None = None,
    http: httpx.AsyncClient | None = None,
) -> WechatRuntime | None:
    settings.require_wechat()
    if not settings.wechat_configured:
        return None
    try:
        targets = parse_wechat_targets(settings.wechat_notify_targets)
    except ValueError as exc:
        raise ConfigError(str(exc)) from exc
    bridge: WechatBridge
    if client is not None:
        bridge = client
    else:
        try:
            bridge = WechatBridgeClient(
                base_url=settings.wechat_bridge_url,
                token=settings.wechat_bridge_token.get_secret_value(),
                timeout=settings.wechat_bridge_timeout_seconds,
                max_attempts=settings.wechat_bridge_max_attempts,
                http=http,
                allowed_targets=targets,
            )
        except ValueError as exc:
            raise ConfigError(str(exc)) from exc
    notifier = WechatNotifier(
        client=bridge,
        targets=targets,
        audit=audit,
        text_limit=settings.wechat_notify_text_limit,
    )
    dispatcher: CommandDispatcher | None = None
    if machine is not None:
        admin_ids = settings.wechat_admin_ids
        dispatcher = CommandDispatcher(
            machine=machine,
            admin_ids=admin_ids,
            allow_all_members=settings.wechat_allow_all_members or "*" in admin_ids,
            audit=audit,
            sender=human_sender,
            nl_enabled=False,
            chat_enabled=False,
            profile=WECHAT_PROFILE,
        )
    return WechatRuntime(
        client=bridge,
        notifier=notifier,
        targets=targets,
        dispatcher=dispatcher,
    )
