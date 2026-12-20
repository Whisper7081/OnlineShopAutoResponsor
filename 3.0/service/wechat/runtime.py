"""个人微信运行时装配（本机 4.x 客户端；网页版桥接已删除）。"""

from __future__ import annotations

from dataclasses import dataclass

from config import ConfigError, Settings
from core.audit import AuditSink
from core.channel import WECHAT_PROFILE
from core.dispatcher import CommandDispatcher, HumanReplySender
from core.intent import IntentParser
from session.machine import SessionMachine
from wechat.notify import WechatNotifier
from wechat.ports import WechatClient, WechatStatus
from wechat.targets import WechatTarget, parse_wechat_targets
from wechat_pc import (
    GuardPolicy,
    HumanPacer,
    PacingPolicy,
    PcDriver,
    PcWechatClient,
    SendGuard,
    WechatautoDriver,
)
from wechat_pc.inbound import PcInboundPump, PcInboundSource


@dataclass(slots=True)
class WechatRuntime:
    client: WechatClient
    notifier: WechatNotifier | None
    targets: tuple[WechatTarget, ...]
    dispatcher: CommandDispatcher | None = None
    inbound: PcInboundPump | None = None

    async def aclose(self) -> None:
        await self.client.aclose()

    async def status(self) -> WechatStatus:
        return await self.client.status()

    @property
    def commands_ready(self) -> bool:
        return self.dispatcher is not None and (
            self.dispatcher.allow_all_members or self.dispatcher.admin_count > 0
        )


def _build_guard(settings: Settings) -> SendGuard:
    try:
        return SendGuard(
            GuardPolicy(
                min_interval_seconds=settings.wechat_pc_min_interval_seconds,
                max_per_minute=settings.wechat_pc_max_per_minute,
                max_per_day=settings.wechat_pc_max_per_day,
                dedupe_seconds=settings.wechat_pc_dedupe_seconds,
                quiet_hours=settings.wechat_pc_quiet_hours,
                breaker_failures=settings.wechat_pc_breaker_failures,
                breaker_cooldown_seconds=settings.wechat_pc_breaker_cooldown_seconds,
            )
        )
    except ValueError as exc:
        raise ConfigError(str(exc)) from exc


def _build_pacer(settings: Settings) -> HumanPacer:
    try:
        return HumanPacer(
            PacingPolicy(
                enabled=settings.wechat_pc_human_pacing,
                base_delay_seconds=settings.wechat_pc_base_delay_seconds,
                per_char_seconds=settings.wechat_pc_per_char_seconds,
                max_delay_seconds=settings.wechat_pc_max_delay_seconds,
                jitter_ratio=settings.wechat_pc_jitter_ratio,
                long_pause_probability=settings.wechat_pc_long_pause_probability,
                long_pause_seconds=settings.wechat_pc_long_pause_seconds,
                active_hours=settings.wechat_pc_active_hours,
                skip_probability=settings.wechat_pc_skip_probability,
            )
        )
    except ValueError as exc:
        raise ConfigError(str(exc)) from exc


def build_wechat_runtime(
    settings: Settings,
    *,
    audit: AuditSink,
    machine: SessionMachine | None = None,
    human_sender: HumanReplySender | None = None,
    intent_parser: IntentParser | None = None,
    client: WechatClient | None = None,
    pc_driver: PcDriver | None = None,
) -> WechatRuntime | None:
    settings.require_wechat()
    if not settings.wechat_configured:
        return None
    try:
        targets = parse_wechat_targets(settings.wechat_notify_targets)
    except ValueError as exc:
        raise ConfigError(str(exc)) from exc
    driver = pc_driver or WechatautoDriver(verify=settings.wechat_pc_verify)
    if client is None:
        client = PcWechatClient(
            driver=driver,
            targets=targets,
            guard=_build_guard(settings),
            pacer=_build_pacer(settings),
        )
    notifier = WechatNotifier(
        client=client,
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
            intent_parser=intent_parser,
            nl_enabled=settings.wechat_nl_enabled,
            confirm_ttl_seconds=settings.wechat_nl_confirm_ttl_seconds,
            chat_enabled=False,
            profile=WECHAT_PROFILE,
        )
    inbound = (
        PcInboundPump(
            source=PcInboundSource(targets=targets),
            crawl_interval_seconds=settings.wechat_pc_inbound_interval_seconds,
        )
        if machine is not None and pc_driver is None and client is not None
        else None
    )
    return WechatRuntime(
        client=client,
        notifier=notifier,
        targets=targets,
        dispatcher=dispatcher,
        inbound=inbound,
    )
