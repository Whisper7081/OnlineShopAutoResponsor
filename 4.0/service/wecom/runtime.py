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
from wecom.crypto import WecomCallbackCrypto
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
    callback_crypto: WecomCallbackCrypto | None = None
    target_chat_id: str = ""
    bot_id: str = ""
    gateway_task: asyncio.Task[None] | None = None
    worker_task: asyncio.Task[None] | None = None
    http: httpx.AsyncClient | None = None

    async def start(self) -> None:
        if self.gateway is not None and self.worker is not None:
            if self.worker_task is not None and not self.worker_task.done():
                return
            reopen = getattr(self.gateway, "reopen", None)
            if callable(reopen):
                reopen()
            self.gateway_task = asyncio.create_task(self.gateway.run(), name="wecom-gateway")
            self.worker_task = asyncio.create_task(self.worker.run(), name="wecom-worker")

    async def stop_inbound(self) -> None:
        if self.gateway is not None:
            self.gateway.stop()
        tasks = (self.worker_task, self.gateway_task)
        self.worker_task = None
        self.gateway_task = None
        for task in tasks:
            if task is not None:
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass

    async def aclose(self) -> None:
        await self.stop_inbound()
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

    callback_crypto = (
        WecomCallbackCrypto(
            token=settings.wecom_callback_token.get_secret_value(),
            encoding_aes_key=settings.wecom_callback_encoding_aes_key.get_secret_value(),
            receive_id=settings.wecom_callback_receive_id,
        )
        if settings.wecom_callback_configured
        else None
    )

    if not settings.wecom_bot_configured and callback_crypto is None:
        notifier: WecomWebhookNotifier | WecomBotNotifier = WecomWebhookNotifier(
            webhook_url=settings.wecom_webhook_url.get_secret_value(),
            audit=audit,
            text_limit=settings.wecom_notify_text_limit,
            http=http,
        )
        return WecomRuntime(None, notifier, None, None, None, http=http)

    shared_http = http or httpx.AsyncClient(timeout=settings.wecom_send_timeout_seconds)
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

    gateway: WecomGateway | None = None
    client: WecomClient | None = None
    worker: WecomWorker | None = None
    bot_notifier: WecomBotNotifier | None = None
    ws_bot_configured = bool(
        settings.wecom_bot_id.strip() and settings.wecom_bot_secret.get_secret_value().strip()
    )
    if ws_bot_configured and settings.wecom_ws_enabled:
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
        bot_notifier = WecomBotNotifier(
            client=client,
            target_chat_id=settings.wecom_target_chat_id,
            audit=audit,
            text_limit=settings.wecom_notify_text_limit,
            http=shared_http,
        )
        worker = WecomWorker(
            gateway=gateway,
            client=client,
            dispatcher=dispatcher,
            audit=audit,
            target_chat_id=settings.wecom_target_chat_id,
            bot_id=settings.wecom_bot_id,
        )

    webhook_url = settings.wecom_webhook_url.get_secret_value()
    chosen_notifier: WecomWebhookNotifier | WecomBotNotifier | None
    if webhook_url and (
        settings.wecom_notify_transport in {"auto", "webhook"} or bot_notifier is None
    ):
        chosen_notifier = WecomWebhookNotifier(
            webhook_url=webhook_url,
            audit=audit,
            text_limit=settings.wecom_notify_text_limit,
            http=shared_http,
        )
    else:
        chosen_notifier = bot_notifier

    return WecomRuntime(
        client,
        chosen_notifier,
        dispatcher,
        gateway,
        worker,
        callback_crypto=callback_crypto,
        target_chat_id=settings.wecom_target_chat_id.strip(),
        bot_id=settings.wecom_bot_id.strip(),
        http=shared_http,
    )
