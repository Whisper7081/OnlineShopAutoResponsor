"""企业微信后端组件装配。"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass

import httpx

from config import Settings
from core.audit import AuditSink
from core.channel import WECOM_PROFILE
from core.chat import ChatResponder
from core.dispatcher import CommandDispatcher, HumanReplySender
from core.intent import IntentParser
from core.learning import JournalSink
from session.machine import SessionMachine
from wecom.client import WecomClient
from wecom.gateway import WecomGateway
from wecom.notify import WecomBotNotifier, WecomWebhookNotifier
from wecom.worker import WecomWorker


@dataclass(slots=True)
class WecomRuntime:
    client: WecomClient | None
    notifier: WecomWebhookNotifier | WecomBotNotifier | None
    dispatcher: CommandDispatcher | None
    gateway: WecomGateway | None
    worker: WecomWorker | None
    gateway_task: asyncio.Task[None] | None = None
    worker_task: asyncio.Task[None] | None = None
    http: httpx.AsyncClient | None = None

    async def start(self) -> None:
        if self.gateway is not None and self.worker is not None:
            self.gateway_task = asyncio.create_task(self.gateway.run(), name="wecom-gateway")
            self.worker_task = asyncio.create_task(self.worker.run(), name="wecom-worker")

    async def aclose(self) -> None:
        if self.gateway is not None:
            self.gateway.stop()
        for task in (self.worker_task, self.gateway_task):
            if task is not None:
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass
        if self.http is not None:
            await self.http.aclose()
        close = getattr(self.notifier, "aclose", None)
        if callable(close):
            await close()


def build_wecom_runtime(
    settings: Settings,
    *,
    machine: SessionMachine,
    audit: AuditSink,
    human_sender: HumanReplySender,
    intent_parser: IntentParser | None = None,
    chat_responder: ChatResponder | None = None,
    journal: JournalSink | None = None,
    http: httpx.AsyncClient | None = None,
) -> WecomRuntime | None:
    settings.require_wecom()
    if not settings.wecom_configured:
        return None
    if not settings.wecom_bot_configured:
        notifier: WecomWebhookNotifier | WecomBotNotifier = WecomWebhookNotifier(
            webhook_url=settings.wecom_webhook_url.get_secret_value(),
            audit=audit,
            text_limit=settings.wecom_notify_text_limit,
            http=http,
        )
        return WecomRuntime(None, notifier, None, None, None, http=http)

    shared_http = http or httpx.AsyncClient(timeout=settings.wecom_send_timeout_seconds)
    gateway = WecomGateway(
        bot_id=settings.wecom_bot_id,
        secret=settings.wecom_bot_secret.get_secret_value(),
        audit=audit,
        url=settings.wecom_ws_url,
        heartbeat_seconds=settings.wecom_ws_heartbeat_seconds,
        timeout=settings.wecom_send_timeout_seconds,
    )
    client = WecomClient(
        gateway=gateway,
        audit=audit,
        max_attempts=settings.wecom_max_send_attempts,
    )
    dispatcher = CommandDispatcher(
        machine=machine,
        admin_ids=settings.wecom_admin_ids,
        allow_all_members=settings.wecom_allow_all_group_members,
        audit=audit,
        sender=human_sender,
        intent_parser=intent_parser,
        nl_enabled=settings.wecom_nl_enabled,
        confirm_ttl_seconds=settings.wecom_nl_confirm_ttl_seconds,
        chat_responder=chat_responder,
        chat_enabled=settings.wecom_chat_enabled,
        chat_max_chars=settings.wecom_chat_max_chars,
        chat_min_interval_seconds=settings.wecom_chat_min_interval_seconds,
        chat_group_per_minute=settings.wecom_chat_group_per_minute,
        journal=journal,
        profile=WECOM_PROFILE,
    )
    bot_notifier = WecomBotNotifier(
        client=client,
        target_chat_id=settings.wecom_target_chat_id,
        audit=audit,
        text_limit=settings.wecom_notify_text_limit,
    )
    webhook_url = settings.wecom_webhook_url.get_secret_value()
    if webhook_url and settings.wecom_notify_transport in {"auto", "webhook"}:
        notifier = WecomWebhookNotifier(
            webhook_url=webhook_url,
            audit=audit,
            text_limit=settings.wecom_notify_text_limit,
            http=shared_http,
        )
    else:
        notifier = bot_notifier
    worker = WecomWorker(
        gateway=gateway,
        client=client,
        dispatcher=dispatcher,
        audit=audit,
        target_chat_id=settings.wecom_target_chat_id,
        bot_id=settings.wecom_bot_id,
    )
    return WecomRuntime(client, notifier, dispatcher, gateway, worker, http=shared_http)
