"""QQ 运行时装配：把配置、客户端、通知器、指令派发器拼成一个可注入对象。

装配原则（见 docs/qq-bot.md）：
- QQ 是**可选通知通道**：三项（AppID / AppSecret / 目标群 openid）全空 → 整体关闭，
  不影响服务启动与自动回复（本地开发不需要 QQ 凭据）；
- 只配了一部分 → 启动即失败（`ConfigError`），不做静默降级；
- 客户端可注入（测试用假实现，不触网）；
- token 缓存、发送客户端、WebSocket 网关**共用一个 AccessTokenManager 与 HTTP 客户端**，
  避免重复取 token，也便于 401 / 4006 统一作废缓存。
"""

from __future__ import annotations

from dataclasses import dataclass

import httpx

from config import Settings
from core.audit import AuditSink
from core.chat import ChatResponder
from core.intent import IntentParser
from core.learning import JournalSink
from qq.client import HttpQQBotClient, QQBotClient
from qq.dispatcher import CommandDispatcher, HumanReplySender
from qq.gateway import QQGateway
from qq.notify import QQGroupNotifier
from qq.token import AccessTokenManager
from session.machine import SessionMachine


@dataclass(slots=True)
class QQRuntime:
    """QQ 通道的运行时句柄；`client` 与 `http` 由本对象负责关闭。

    `gateway` 仅在 `QQ_WS_ENABLED=true` 时由 main 注入，供 `/api/qq/status` 暴露连接状态。
    """

    client: QQBotClient
    notifier: QQGroupNotifier
    dispatcher: CommandDispatcher
    group_openid: str
    token_manager: AccessTokenManager
    http: httpx.AsyncClient | None = None
    gateway: QQGateway | None = None

    async def aclose(self) -> None:
        await self.client.aclose()
        if self.http is not None:
            await self.http.aclose()


def _qq_bot_fields(settings: Settings) -> list[str]:
    """返回已填写的 Bot 三项配置名（用于判断「全空 / 部分配置」）。"""
    present: list[str] = []
    if settings.qq_bot_appid.strip():
        present.append("QQ_BOT_APPID")
    if settings.qq_bot_secret.get_secret_value().strip():
        present.append("QQ_BOT_SECRET")
    if settings.qq_target_group_openid.strip():
        present.append("QQ_TARGET_GROUP_OPENID")
    return present


def build_qq_runtime(
    settings: Settings,
    *,
    machine: SessionMachine,
    audit: AuditSink,
    client: QQBotClient | None = None,
    human_sender: HumanReplySender | None = None,
    intent_parser: IntentParser | None = None,
    chat_responder: ChatResponder | None = None,
    journal: JournalSink | None = None,
) -> QQRuntime | None:
    """按配置装配 QQ 通道；未配置返回 None，部分配置抛 ConfigError。

    `human_sender` 是闲鱼通道（`XianyuChannel.send_to`），供 `/reply` 代发使用；
    不注入时 `/reply` 会明确报错，`/note` 仍可用。
    `intent_parser` 用于自然语言指令（`QQ_NL_ENABLED=true` 时生效），只产出提议、不执行。
    `chat_responder` 用于群内 LLM 问答（`QQ_CHAT_ENABLED=true` 时生效），只回答不改状态。
    """
    if not _qq_bot_fields(settings):
        return None

    settings.require_qq()

    http = httpx.AsyncClient(timeout=settings.qq_send_timeout_seconds)
    token_manager = AccessTokenManager(
        appid=settings.qq_bot_appid,
        secret=settings.qq_bot_secret.get_secret_value(),
        token_url=settings.qq_token_url,
        http=http,
        refresh_margin=settings.qq_token_refresh_margin_seconds,
        audit=audit,
    )
    bot_client: QQBotClient = (
        client
        if client is not None
        else HttpQQBotClient(
            api_base=settings.qq_api_base,
            group_openid=settings.qq_target_group_openid,
            token_manager=token_manager,
            http=http,
            audit=audit,
            max_attempts=settings.qq_max_send_attempts,
            text_limit=settings.qq_notify_text_limit,
            timeout=settings.qq_send_timeout_seconds,
        )
    )
    notifier = QQGroupNotifier(
        client=bot_client,
        group_openid=settings.qq_target_group_openid,
        audit=audit,
        text_limit=settings.qq_notify_text_limit,
    )
    dispatcher = CommandDispatcher(
        machine=machine,
        admin_ids=settings.qq_admin_ids,
        allow_all_members=settings.qq_allow_all_group_members or ("*" in settings.qq_admin_ids),
        audit=audit,
        notifier=notifier,
        sender=human_sender,
        intent_parser=intent_parser,
        nl_enabled=settings.qq_nl_enabled,
        confirm_ttl_seconds=settings.qq_nl_confirm_ttl_seconds,
        chat_responder=chat_responder,
        chat_enabled=settings.qq_chat_enabled,
        chat_max_chars=settings.qq_chat_max_chars,
        chat_min_interval_seconds=settings.qq_chat_min_interval_seconds,
        chat_group_per_minute=settings.qq_chat_group_per_minute,
        journal=journal,
    )
    return QQRuntime(
        client=bot_client,
        notifier=notifier,
        dispatcher=dispatcher,
        group_openid=settings.qq_target_group_openid,
        token_manager=token_manager,
        http=http,
    )
