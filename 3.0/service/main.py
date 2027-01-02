"""FastAPI 入口。

启动即校验，缺一即失败（不允许静默降级）：
- `agent/reply-rules.md` 必须存在且非空 → 否则抛 ReplyRulesError，服务起不来；
- LLM 配置必须齐全。

桌面端「暂停自动回复」开关与 QQ 群 `pause`/`resume` 指令共用
`/api/sessions/{buyer_id}/pause|resume`，状态切换一律走 SessionMachine（带审计）。
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import hmac
import json
import logging
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import datetime
from typing import Any, Literal, cast
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from pydantic import BaseModel, Field

from adapter_wiring import (
    BackgroundTaskSlot,
    make_qq_send,
    make_wechat_send,
    make_wecom_send,
)
from agent.builtin_tools import build_builtin_tools
from agent.chat import GroupChatResponder
from agent.context import ItemTracker, SessionContextProvider
from agent.guard import check_reply
from agent.intent import LLMIntentParser
from agent.llm import HttpLLMClient, LLMClient
from agent.llm_tool_model import LLMClientToolModel, SingleTurnAgentRunner
from agent.mcp_client import McpToolRegistry, load_mcp_server_specs
from agent.persona import PersonaRegistry, load_persona_specs
from agent.providers import ProviderRegistry, ProviderSpec, load_provider_specs
from agent.rag import HttpEmbeddingClient, HybridRetriever
from agent.ratelimit import SlidingWindowLimiter
from agent.rules import ReplyRules, build_system_prompt, load_reply_rules
from agent.tooling import ControlledToolAgent
from alerts import AlertItem, AlertKind, build_alerts
from config import ConfigError, Settings, get_settings
from core.adapters import AdapterManager, AdapterNotConfiguredError, AdapterNotFoundError
from core.agent import JsonlTraceStore, TraceStore
from core.audit import AuditEntry, AuditSink, InMemoryAuditLog, JsonlAuditLog
from core.channel_adapters import build_default_adapter_manager
from core.notify import CompositeNotifier, Notifier, ReplyReporter
from core.plugins import PluginRegistry
from core.reply_report import ReplyReportAggregator
from core.scheduler import UmoScheduler
from core.unified_pipeline import ChannelDispatchResult, UnifiedPipeline, UnifiedStatus
from items_kb import (
    ItemImageRecord,
    ItemKnowledgeError,
    ItemKnowledgeRecord,
    ItemKnowledgeStore,
)
from learning import (
    DailySummarizer,
    DailySummaryJob,
    LearningRecorder,
    LearningStore,
    Playbook,
)
from learning.models import BuyerProfile
from monitor.dashboard import DashboardSnapshot, scrape_dashboard
from monitor.overview import (
    OVERVIEW_MAX_DAYS,
    OVERVIEW_MIN_DAYS,
    build_overview_snapshot,
)
from monitor.questions import (
    MAX_DAYS as MONITOR_MAX_DAYS,
)
from monitor.questions import (
    MAX_LIMIT as MONITOR_MAX_LIMIT,
)
from monitor.questions import (
    build_question_report,
)
from monitor.service import MonitorService
from pipeline import OutcomeStatus, SupportAgent
from qq.client import QQBotClient
from qq.events import VALIDATION_OP
from qq.gateway import QQGateway
from qq.ingest import handle_event
from qq.models import QQEventResponse, QQStatusView, QQWebhookEvent
from qq.runtime import QQRuntime, build_qq_runtime
from qq.signature import sign_validation, verify_event_signature
from qq.ws_worker import QQWebSocketWorker
from session.machine import SessionMachine
from session.models import BuyerSession, SessionTransitionError
from session.store import InMemorySessionStore, RedisSessionStore, SessionStore
from wechat.ingest import handle_wechat_event
from wechat.models import WechatInboundEvent, WechatStatusView
from wechat.runtime import WechatRuntime, build_wechat_runtime
from wecom.events import parse_message as parse_wecom_message
from wecom.models import WecomStatusView
from wecom.runtime import WecomRuntime, build_wecom_runtime
from worker import InboundWorker
from xianyu.credentials import (
    XIANYU_COOKIE_SECRET,
    CredentialStoreError,
    SecretStore,
    default_secret_store,
)
from xianyu.login_service import (
    AuthStatus,
    CookieValidator,
    LoginOutcome,
    login_with_cookie,
    logout_cookie,
    read_auth_status,
)
from xianyu.mock import MockXianyuChannel
from xianyu.protocol import InboundMessage, XianyuChannel
from xianyu.pyxianyu_channel import PyxianyuChannel
from xianyu_sync import Kind, SyncProgress, XianyuSync

logger = logging.getLogger(__name__)

VIEW_MESSAGE_LIMIT = 10

#: 会话列表里「最近一条消息」的展示长度上限（不返回整段历史）
LIST_MESSAGE_LIMIT = 120

#: 审计查询单次最多返回条数（防止一次读入整个 JSONL）
AUDIT_MAX_LIMIT = 500

#: 不需要本地 API token 的路由：健康检查与各平台带自身签名的回调入口。
_PUBLIC_API_PATHS = frozenset(
    {
        "/healthz",
        "/api/qq/events",
        "/api/wecom/events",
    }
)
_PUBLIC_API_PREFIXES = ("/docs", "/redoc", "/openapi.json")


def _is_public_api_path(path: str) -> bool:
    return (
        path in _PUBLIC_API_PATHS
        or path.startswith(_PUBLIC_API_PREFIXES)
    )


def _request_api_token(request: Request) -> str:
    """从 Authorization: Bearer 或 X-API-Token 读取调用方提供的本地 API token。"""
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return request.headers.get("x-api-token", "").strip()


def _install_api_auth(app: FastAPI, settings: Settings) -> None:
    """给桌面端/本地调用用的 HTTP API 加统一 token 与 Host/Origin 门禁。

    平台回调路由自身带签名校验，/healthz 与 /docs 保持公开；其余 /api/* 必须携带
    主进程注入的本地 API token，防止同机其他进程或网页绕过 Electron 密码门。
    """
    if not settings.local_api_auth_enabled:
        logger.warning("LOCAL_API_AUTH_ENABLED=false：本地 HTTP API 鉴权已关闭（仅限开发/测试）")
        return
    expected = settings.local_api_token.get_secret_value().strip()
    allowed_hosts = {
        host.strip().lower()
        for host in settings.local_api_allowed_hosts.split(",")
        if host.strip()
    } or {"127.0.0.1", "localhost", "::1"}

    def _origin_allowed(origin: str) -> bool:
        if origin == "app://desktop":
            return True
        try:
            parts = urlsplit(origin)
        except ValueError:
            return False
        return (
            parts.scheme in {"http", "https"}
            and (parts.hostname or "").lower() in allowed_hosts
        )

    @app.middleware("http")
    async def _local_api_guard(request: Request, call_next: Any) -> Any:
        if request.method == "OPTIONS" or _is_public_api_path(request.url.path):
            return await call_next(request)
        host = request.headers.get("host", "").strip().lower()
        hostname = host.split(":", 1)[0].strip("[]")
        if hostname and hostname not in allowed_hosts:
            return JSONResponse(status_code=400, content={"detail": "非法 Host 请求头"})
        origin = request.headers.get("origin", "").strip().lower()
        if origin and not _origin_allowed(origin):
            return JSONResponse(status_code=403, content={"detail": "非法 Origin 请求头"})
        if not expected:
            return JSONResponse(status_code=503, content={"detail": "本地 API 令牌未配置"})
        provided = _request_api_token(request)
        if not provided or not hmac.compare_digest(provided, expected):
            return JSONResponse(status_code=401, content={"detail": "缺少或无效的本地 API 令牌"})
        return await call_next(request)


def _ensure_api_auth_configured(settings: Settings) -> None:
    """开启本地 API 鉴权却没有 token 时启动期显式失败，禁止无鉴权裸奔。"""
    if settings.local_api_auth_enabled and not settings.local_api_token.get_secret_value().strip():
        raise ConfigError(
            "缺少 LOCAL_API_TOKEN：桌面端会由主进程注入；独立启动后端时请设置该环境变量，"
            "或仅在开发/测试环境设置 LOCAL_API_AUTH_ENABLED=false"
        )


# --------------------------------------------------------------------- 模型
class HealthResponse(BaseModel):
    status: str
    rules_sha256: str
    session_backend: str
    xianyu_backend: str
    llm_active: str
    qq_configured: bool
    wecom_configured: bool = False
    wechat_configured: bool = False
    learning_enabled: bool = False


class AdapterHealthView(BaseModel):
    instance_id: str
    channel: str
    running: bool
    healthy: bool
    detail: str = ""


class AdaptersListResponse(BaseModel):
    count: int
    adapters: list[AdapterHealthView] = Field(default_factory=list)


class AdapterSchemasResponse(BaseModel):
    schemas: dict[str, list[dict[str, Any]]] = Field(default_factory=dict)


class AdapterToggleRequest(BaseModel):
    enabled: bool


class TracesResponse(BaseModel):
    umo: str
    count: int
    traces: list[dict[str, Any]] = Field(default_factory=list)


class McpToolView(BaseModel):
    name: str
    raw_name: str
    access: str
    description: str = ""


class McpServerStatusView(BaseModel):
    name: str
    transport: str
    connected: bool
    tool_count: int
    tools: list[McpToolView] = Field(default_factory=list)
    last_error: str | None = None


class McpToolsResponse(BaseModel):
    server_count: int
    tool_count: int
    servers: list[McpServerStatusView] = Field(default_factory=list)


class PersonaView(BaseModel):
    persona_id: str
    name: str
    umo_prefixes: list[str] = Field(default_factory=list)
    has_appendix: bool = False


class PersonasResponse(BaseModel):
    count: int
    personas: list[PersonaView] = Field(default_factory=list)


class PluginView(BaseModel):
    plugin_id: str
    name: str
    version: str = "1.0.0"
    description: str = ""
    enabled: bool = True


class PluginsResponse(BaseModel):
    count: int
    plugins: list[PluginView] = Field(default_factory=list)


class PluginToggleRequest(BaseModel):
    enabled: bool


class ScheduledJobView(BaseModel):
    job_id: str
    name: str
    umo: str
    interval_seconds: float
    enabled: bool
    description: str = ""
    run_count: int = 0
    last_run_at: str | None = None
    last_error: str | None = None


class SchedulerJobsResponse(BaseModel):
    count: int
    jobs: list[ScheduledJobView] = Field(default_factory=list)


class JobToggleRequest(BaseModel):
    enabled: bool


class SyncResult(BaseModel):
    count: int
    failed: int = 0


class ChannelStatus(BaseModel):
    sync: dict[Kind, SyncProgress] = Field(default_factory=dict)
    last_error: str | None = None
    backend: str
    connected: bool
    # 登录态（钥匙串）：桌面端页面 1 只展示「已配置/未配置」与脱敏账号，不回显 Cookie
    cookie_configured: bool = False
    unb_masked: str | None = None
    auth_detail: str = ""
    # 本地记录的保存时间与「按保存时间估算」的预计过期时间（ISO8601 UTC）；不是平台权威值
    saved_at: str | None = None
    expires_at: str | None = None


class AlertItemView(BaseModel):
    ts: str
    kind: str
    event: str
    buyer_id: str
    msg_id: str | None = None
    summary: str = ""
    result: str = "ok"
    detail: dict[str, str] = Field(default_factory=dict)


class AlertsResponse(BaseModel):
    # count 为过滤后总条数；alerts 按时间倒序且受 limit 截断
    count: int
    alerts: list[AlertItemView] = Field(default_factory=list)


class MonitorQuestionView(BaseModel):
    question: str
    count: int
    buyer_count: int
    last_seen: str = ""
    topics: list[str] = Field(default_factory=list)


class MonitorTopicView(BaseModel):
    topic: str
    question_count: int
    rules_covered: bool
    item_covered: bool | None = None
    gap: bool = False


class MonitorQuestionsResponse(BaseModel):
    # 只读聚合：来源为本地互动流水；days/limit 已按后端上下限钳制
    days: int
    scanned_messages: int
    question_messages: int
    questions: list[MonitorQuestionView] = Field(default_factory=list)
    topics: list[MonitorTopicView] = Field(default_factory=list)
    gaps: list[MonitorTopicView] = Field(default_factory=list)
    item_id: str | None = None
    item_found: bool | None = None
    generated_at: str


class DailyStatView(BaseModel):
    date: str
    inbound_messages: int
    auto_replies: int
    customizations: int
    escalations: int
    rate_limited: int
    alerts: int


class ReasonCountView(BaseModel):
    reason: str
    count: int


class ChannelMetricsView(BaseModel):
    channel: str
    notify_ok: int
    notify_failed: int
    commands: int
    chat_answers: int
    nl_confirmed: int
    conflicts: int = 0


class HotItemStatView(BaseModel):
    item_id: str
    title: str
    buyer_count: int
    has_notes: bool
    image_count: int


class SessionSummaryView(BaseModel):
    total: int
    auto: int
    paused: int
    closed: int


class CustomerSummaryView(BaseModel):
    total_profiles: int
    with_customization: int
    received: int
    deletable: int
    playbook_entries: int
    total_playbook_hits: int


class MonitorOverviewResponse(BaseModel):
    days: int
    generated_at: str
    data_note: str
    sessions: SessionSummaryView
    customers: CustomerSummaryView
    today: DailyStatView
    window_totals: DailyStatView
    auto_reply_rate: float
    daily: list[DailyStatView]
    escalation_reasons: list[ReasonCountView]
    channels: list[ChannelMetricsView]
    hot_items: list[HotItemStatView]


class DashboardMetricView(BaseModel):
    label: str
    value: str


class DashboardResponse(BaseModel):
    """看板抓取结果（P3，@experimental）：数值为抓取值，非闲鱼官方 API 数据。"""

    ok: bool
    source: str = "scraped"
    url: str = ""
    title: str = ""
    fetched_at: str = ""
    metrics: list[DashboardMetricView] = Field(default_factory=list)
    text_excerpt: str = ""
    note: str = ""
    error: str | None = None


class ItemView(BaseModel):
    item_id: str
    title: str = ""
    description: str = ""
    price: str = ""
    condition: str = ""
    attributes: dict[str, str] = Field(default_factory=dict)
    image_urls: list[str] = Field(default_factory=list)


class ItemImageView(BaseModel):
    image_id: str
    filename: str
    mime_type: str
    send_note: str
    public_url: str = ""
    created_at: str = ""


class ItemKnowledgeSummaryView(BaseModel):
    item_id: str
    title: str = ""
    price: str = ""
    has_notes: bool = False
    aliases: list[str] = Field(default_factory=list)
    image_count: int = 0
    updated_at: str = ""


class ItemKnowledgeListResponse(BaseModel):
    count: int
    items: list[ItemKnowledgeSummaryView] = Field(default_factory=list)


class ItemKnowledgeDetailView(BaseModel):
    item_id: str
    title: str = ""
    description: str = ""
    price: str = ""
    condition: str = ""
    attributes: dict[str, str] = Field(default_factory=dict)
    source_image_urls: list[str] = Field(default_factory=list)
    notes: str = ""
    aliases: list[str] = Field(default_factory=list)
    images: list[ItemImageView] = Field(default_factory=list)
    updated_at: str = ""


class SaveItemKnowledgeRequest(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    notes: str = Field(default="", max_length=20000)
    aliases: list[str] = Field(default_factory=list, max_length=30)


class UploadItemImageRequest(BaseModel):
    content_base64: str = Field(min_length=1, max_length=12_000_000)
    mime_type: str = Field(min_length=1, max_length=64)
    send_note: str = Field(min_length=1, max_length=300)
    public_url: str = Field(default="", max_length=1000)


class DeleteItemImageResponse(BaseModel):
    item_id: str
    image_id: str
    deleted: bool


class RulesReloadResponse(BaseModel):
    sha256: str
    loaded_at: str
    path: str


class QQValidationResponse(BaseModel):
    """op=13 回调地址校验的响应体：原样返回 plain_token 并附 Ed25519 签名。"""

    plain_token: str
    signature: str


class XianyuLoginRequest(BaseModel):
    # 仅供扫码主进程提交，不回显、不写日志。
    cookie: str = Field(min_length=1, max_length=65536, repr=False)


class XianyuLoginResponse(BaseModel):
    ok: bool
    unb_masked: str | None = None
    message: str = ""
    channel_reconnected: bool = False
    saved_at: str | None = None
    expires_at: str | None = None


class XianyuLogoutResponse(BaseModel):
    ok: bool
    message: str = ""
    disconnected: bool = False


class ProviderStatusView(BaseModel):
    name: str
    model: str
    active: bool
    failures: int
    last_error: str | None = None
    roles: list[str] = Field(default_factory=list)


class ProvidersResponse(BaseModel):
    active: str
    providers: list[ProviderStatusView] = Field(default_factory=list)


class SwitchRequest(BaseModel):
    name: str = Field(min_length=1)


class LlmTestRequest(BaseModel):
    name: str = Field(min_length=1)


class LlmTestResponse(BaseModel):
    ok: bool
    name: str
    model: str
    latency_ms: int
    detail: str


class InboundRequest(BaseModel):
    msg_id: str = Field(min_length=1)
    buyer_id: str = Field(min_length=1)
    buyer_nick: str = ""
    text: str = ""
    item_id: str | None = None
    # 仅 mock 联调用：模拟买家发来的图片 URL（真实通道由适配层解析）
    image_urls: tuple[str, ...] = ()


class SimulateResponse(BaseModel):
    status: OutcomeStatus
    reply: str | None = None
    reason: str | None = None


class PauseRequest(BaseModel):
    actor: str = Field(default="desktop", min_length=1)
    reason: str = "manual"


class ResumeRequest(BaseModel):
    actor: str = Field(default="desktop", min_length=1)


class ChatMessageView(BaseModel):
    role: str
    text: str
    ts: str = ""
    msg_id: str | None = None
    item_id: str | None = None
    image_urls: list[str] = Field(default_factory=list)


class SessionView(BaseModel):
    buyer_id: str
    buyer_nick: str = ""
    item_ids: list[str] = Field(default_factory=list)
    state: str
    pause_reason: str | None = None
    messages: list[str] = Field(default_factory=list)
    rich_messages: list[ChatMessageView] = Field(default_factory=list)


class ResumeResponse(SessionView):
    history: list[str] = Field(default_factory=list)


class SessionListItem(BaseModel):
    """会话列表项：列表页需要的字段，不含完整历史."""

    buyer_id: str
    buyer_nick: str = ""
    item_ids: list[str] = Field(default_factory=list)
    image_count: int = 0
    state: str
    pause_reason: str | None = None
    updated_at: str
    message_count: int = 0
    last_message: str | None = None


class SessionsResponse(BaseModel):
    # count 为过滤后的会话总数；sessions 受 limit 截断（前端据此提示是否只显示了一部分）
    count: int
    sessions: list[SessionListItem] = Field(default_factory=list)


class AuditEntryView(BaseModel):
    ts: str
    event: str
    actor: str
    target: str = ""
    msg_id: str | None = None
    summary: str = ""
    result: str = "ok"
    extra: dict[str, Any] = Field(default_factory=dict)


class AuditResponse(BaseModel):
    # count 为过滤后的总条数；entries 受 limit 截断且按时间倒序
    count: int
    entries: list[AuditEntryView] = Field(default_factory=list)


class ProfileView(BaseModel):
    buyer_id: str
    nick: str = ""
    message_count: int = 0
    customizations: int = 0
    human_replies: int = 0
    key_points: list[str] = Field(default_factory=list)
    last_seen: str = ""
    received_at: str | None = None
    days_since_received: int | None = None
    # 已确认收货满 7 天：前端可提示「可以删除档案」，删除动作由人工触发
    deletable: bool = False
    item_ids: list[str] = Field(default_factory=list)
    order_count: int = 0
    image_count: int = 0


class BuyerItemSummaryView(BaseModel):
    item_id: str
    title: str = ""
    price: str = ""
    has_notes: bool = False
    image_url: str | None = None


class BuyerOrderView(BaseModel):
    order_id: str
    ts: str = ""
    kind: str = "order_message"
    item_id: str | None = None
    summary: str = ""
    status: str = "recorded"
    image_urls: list[str] = Field(default_factory=list)


class BuyerImageView(BaseModel):
    media_id: str
    ts: str = ""
    role: str = "buyer"
    url: str
    item_id: str | None = None
    caption: str = ""


class BuyerRecordView(BaseModel):
    profile: ProfileView
    session_state: str | None = None
    items: list[BuyerItemSummaryView] = Field(default_factory=list)
    orders: list[BuyerOrderView] = Field(default_factory=list)
    images: list[BuyerImageView] = Field(default_factory=list)
    messages: list[ChatMessageView] = Field(default_factory=list)


class ProfilesResponse(BaseModel):
    count: int
    profiles: list[ProfileView]


class SummaryView(BaseModel):
    date: str
    summary: str
    counts: dict[str, int] = Field(default_factory=dict)
    profile_count: int = 0
    playbook_added: int = 0


class SummaryFileView(BaseModel):
    date: str
    content: str


class SummariesResponse(BaseModel):
    summaries: list[SummaryFileView]


class PlaybookEntryView(BaseModel):
    entry_id: str
    trigger: str
    reply: str
    source: str = ""
    created_at: str = ""
    hits: int = 0


class PlaybookResponse(BaseModel):
    count: int
    entries: list[PlaybookEntryView]


class DeleteProfileResponse(BaseModel):
    buyer_id: str
    deleted: bool


def _view(session: BuyerSession) -> SessionView:
    recent = session.recent(VIEW_MESSAGE_LIMIT)
    return SessionView(
        buyer_id=session.buyer_id,
        buyer_nick=session.buyer_nick,
        item_ids=list(session.item_ids),
        state=session.state.value,
        pause_reason=session.pause_reason,
        messages=[f"{m.role.value}:{m.text}" for m in recent],
        rich_messages=[
            ChatMessageView(
                role=m.role.value,
                text=m.text,
                ts=m.ts,
                msg_id=m.msg_id,
                item_id=m.item_id,
                image_urls=list(m.image_urls),
            )
            for m in recent
        ],
    )


def _last_message_summary(session: BuyerSession) -> str | None:
    """列表页的「最近一条消息」：一条摘要，超长截断."""
    if not session.messages:
        return None
    last = session.messages[-1]
    text = f"{last.role.value}: {last.text}"
    if len(text) <= LIST_MESSAGE_LIMIT:
        return text
    return text[: LIST_MESSAGE_LIMIT - 1] + "…"


def _list_item(session: BuyerSession) -> SessionListItem:
    image_count = sum(len(m.image_urls) for m in session.messages)
    return SessionListItem(
        buyer_id=session.buyer_id,
        buyer_nick=session.buyer_nick,
        item_ids=list(session.item_ids),
        image_count=image_count,
        state=session.state.value,
        pause_reason=session.pause_reason,
        updated_at=session.updated_at,
        message_count=len(session.messages),
        last_message=_last_message_summary(session),
    )


def _audit_entries(request: Request) -> list[AuditEntry]:
    """读取审计记录；当前只支持 JSONL 与内存实现，其它实现明确 503."""
    audit = request.app.state.audit
    if isinstance(audit, (JsonlAuditLog, InMemoryAuditLog)):
        return audit.read_all()
    raise HTTPException(status_code=503, detail="当前审计实现不支持查询")


def _build_store(settings: Settings) -> SessionStore:
    if settings.session_backend == "redis":
        return RedisSessionStore(settings.redis_url)
    return InMemorySessionStore()


def _build_channel(settings: Settings, secret_store: SecretStore | None = None) -> XianyuChannel:
    """按配置选择通道：mock（默认）或 pyxianyu 真实通道。"""
    if settings.xianyu_backend == "pyxianyu":
        return PyxianyuChannel(secret_store=secret_store or default_secret_store())
    return MockXianyuChannel()


def _secret_store(request: Request) -> SecretStore:
    """懒取钥匙串实现：非 Windows 平台缺省实现会抛 CredentialStoreError，由调用方兜住。"""
    store = getattr(request.app.state, "secret_store", None)
    if store is None:
        store = default_secret_store()
        request.app.state.secret_store = store
    return cast(SecretStore, store)


def _default_llm_factory(settings: Settings) -> Callable[[ProviderSpec], LLMClient]:
    """按供应商配置造 HTTP 客户端；超时与厂商私有字段都从配置来。"""

    def build(spec: ProviderSpec) -> LLMClient:
        return HttpLLMClient(
            api_key=spec.api_key,
            base_url=spec.base_url,
            model=spec.model,
            timeout=settings.llm_timeout_seconds,
            extra_body=spec.extra_body,
        )

    return build


async def _dispatch_wecom_command(
    dispatcher: Any, event: Any
) -> ChannelDispatchResult:
    outcome = await dispatcher.handle(event)
    return ChannelDispatchResult(
        handled=outcome.handled,
        reply=outcome.reply,
        reason=outcome.reason,
    )


def _registry(request: Request) -> ProviderRegistry | None:
    return cast(ProviderRegistry | None, getattr(request.app.state, "llm_registry", None))


def _alert_view(item: AlertItem) -> AlertItemView:
    return AlertItemView(
        ts=item.ts,
        kind=item.kind.value,
        event=item.event,
        buyer_id=item.buyer_id,
        msg_id=item.msg_id,
        summary=item.summary,
        result=item.result,
        detail=dict(item.detail),
    )


def _providers_view(registry: ProviderRegistry) -> ProvidersResponse:
    return ProvidersResponse(
        active=registry.active_name,
        providers=[
            ProviderStatusView(
                name=status.name,
                model=status.model,
                active=status.active,
                failures=status.failures,
                last_error=status.last_error,
                roles=list(status.roles),
            )
            for status in registry.status()
        ],
    )


# --------------------------------------------------------------------- 工厂
def create_app(
    *,
    settings: Settings | None = None,
    channel: XianyuChannel | None = None,
    store: SessionStore | None = None,
    llm: LLMClient | None = None,
    llm_factory: Callable[[ProviderSpec], LLMClient] | None = None,
    qq_client: QQBotClient | None = None,
    secret_store: SecretStore | None = None,
    xianyu_validator: CookieValidator | None = None,
) -> FastAPI:
    resolved = settings or get_settings()
    _ensure_api_auth_configured(resolved)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        rules: ReplyRules = load_reply_rules(resolved.reply_rules_path)
        # 单供应商模式这里等价于 require_llm()；多供应商模式会校验每家的 key 是否就绪
        provider_specs = load_provider_specs(resolved)

        audit = JsonlAuditLog(resolved.audit_log_path)
        session_store = store if store is not None else _build_store(resolved)
        machine = SessionMachine(session_store, audit, history_limit=resolved.session_history_limit)
        # 闲鱼通道先建对象、后连接：QQ 的 /reply 需要它做真人代发
        chat_channel = channel if channel is not None else _build_channel(resolved, secret_store)

        registry: ProviderRegistry | None = None
        llm_client: LLMClient
        if llm is not None:
            # 测试/定制注入的单一客户端：不参与供应商切换
            llm_client = llm
        else:
            registry = ProviderRegistry(
                provider_specs,
                factory=llm_factory or _default_llm_factory(resolved),
                audit=audit,
                active=resolved.llm_provider or None,
            )
            llm_client = registry

        fast_llm: LLMClient = (
            registry.for_role("chat_fast") if registry is not None else llm_client
        )
        agent_llm: LLMClient = (
            registry.for_role("chat_agent") if registry is not None else llm_client
        )
        vision_llm: LLMClient | None = (
            registry.for_role("vision") if registry is not None else None
        )

        # 自然语言指令解析器（仅 QQ_NL_ENABLED=true 时构造；只产出提议，不执行）
        intent_parser = (
            LLMIntentParser(fast_llm)
            if resolved.qq_nl_enabled or resolved.wecom_nl_enabled
            else None
        )
        # 群答疑的只读上下文（QQ_CHAT_CONTEXT_ENABLED=true 时启用；只读、脱敏）
        item_tracker = ItemTracker()
        context_provider = (
            SessionContextProvider(
                store=session_store,
                tracker=item_tracker,
                item_lookup=chat_channel.get_item_info,
            )
            if resolved.qq_chat_context_enabled or resolved.wecom_chat_context_enabled
            else None
        )
        # 群内 LLM 问答（仅 QQ_CHAT_ENABLED=true 时构造；只回答，不碰买家会话）
        chat_responder = (
            GroupChatResponder(
                llm=fast_llm,
                rules=rules,
                max_chars=resolved.qq_chat_max_chars,
                context_provider=context_provider,
            )
            if resolved.qq_chat_enabled or resolved.wecom_chat_enabled
            else None
        )
        app.state.chat_responder = chat_responder

        # 学习/记忆：客户档案、话术库、每日总结（数据只落本地，不进仓库）
        learning_store = LearningStore(resolved.learning_data_dir)
        playbook = Playbook(
            learning_store,
            max_entries=resolved.playbook_max_entries,
            inject_chars=resolved.playbook_inject_chars,
            max_reply_chars=resolved.max_reply_chars,
        )
        recorder = LearningRecorder(learning_store)
        summarizer = DailySummarizer(
            llm=fast_llm,
            store=learning_store,
            playbook=playbook,
            audit=audit,
            max_reply_chars=resolved.max_reply_chars,
        )
        summary_job = (
            DailySummaryJob(summarizer=summarizer, audit=audit, at=resolved.daily_summary_at)
            if resolved.learning_enabled
            else None
        )

        # QQ 是可选通知通道：三项全空则关闭；半配置在 build 内即抛 ConfigError。
        # 放在连通道之前，配置失败时不会留下未关闭的通道连接。
        qq_runtime = build_qq_runtime(
            resolved,
            machine=machine,
            audit=audit,
            client=qq_client,
            human_sender=chat_channel,
            intent_parser=intent_parser,
            chat_responder=chat_responder,
            journal=recorder,
        )
        wecom_runtime = build_wecom_runtime(
            resolved,
            machine=machine,
            audit=audit,
            human_sender=chat_channel,
            intent_parser=intent_parser,
            chat_responder=chat_responder,
            journal=recorder,
        )
        wechat_runtime = build_wechat_runtime(
            resolved,
            audit=audit,
            machine=machine,
            human_sender=chat_channel,
            intent_parser=intent_parser,
        )
        notifiers: list[Notifier] = []
        if qq_runtime is not None:
            notifiers.append(qq_runtime.notifier)
        if wecom_runtime is not None and wecom_runtime.notifier is not None:
            notifiers.append(wecom_runtime.notifier)
        if wechat_runtime is not None and wechat_runtime.notifier is not None:
            notifiers.append(wechat_runtime.notifier)
        combined_notifier: Notifier | None = (
            CompositeNotifier(tuple(notifiers)) if notifiers else None
        )
        # 回复汇报旁路：QQ 群机器人把其他渠道的回复摘要同步到群里；
        # 默认按窗口合并，避免每条回复占用一次主动消息额度。
        reply_reporter: ReplyReporter | None = None
        if qq_runtime is not None:
            if resolved.reply_report_window_seconds > 0:
                reply_reporter = ReplyReportAggregator(
                    inner=qq_runtime.notifier,
                    window_seconds=resolved.reply_report_window_seconds,
                )
            else:
                reply_reporter = qq_runtime.notifier
        for runtime in (qq_runtime, wecom_runtime, wechat_runtime):
            dispatcher = getattr(runtime, "dispatcher", None)
            if dispatcher is not None:
                dispatcher.set_reporter(reply_reporter)
        # 经营侧监控（异常识别 / 议价频率 / 高频问题）：只告警，不自动处置
        monitor_service = MonitorService(
            audit=audit,
            notifier=combined_notifier,
            journal_reader=learning_store,
        )
        await chat_channel.connect()

        app.state.rules = rules
        app.state.machine = machine
        app.state.channel = chat_channel
        app.state.session_store = session_store
        app.state.llm_registry = registry
        app.state.audit = audit
        app.state.secret_store = secret_store
        app.state.qq = qq_runtime
        app.state.wecom = wecom_runtime
        app.state.wechat = wechat_runtime
        wechat_slot: BackgroundTaskSlot | None = None
        if wechat_runtime is not None and wechat_runtime.inbound is not None:
            inbound_pump = wechat_runtime.inbound

            async def _handle_wechat_inbound(event: WechatInboundEvent) -> None:
                await handle_wechat_event(
                    runtime=wechat_runtime,
                    audit=audit,
                    payload=event,
                    pipeline=cast(
                        UnifiedPipeline | None,
                        getattr(app.state, "unified_pipeline", None),
                    ),
                )

            inbound_pump.bind(_handle_wechat_inbound)
            wechat_slot = BackgroundTaskSlot(
                lambda: (inbound_pump.run(), None),
                name="wechat-pc-inbound",
            )
        app.state.wechat_slot = wechat_slot
        app.state.monitor = monitor_service
        app.state.learning_store = learning_store
        app.state.playbook = playbook
        app.state.summarizer = summarizer
        app.state.summary_job = summary_job
        items_kb = ItemKnowledgeStore(resolved.items_data_dir)
        app.state.items_kb = items_kb
        rate_limiter = SlidingWindowLimiter(
            resolved.auto_reply_rate_limit_per_minute, window_seconds=60.0
        )
        trace_store = JsonlTraceStore(resolved.trace_log_path)
        app.state.trace_store = trace_store
        mcp_specs = load_mcp_server_specs(resolved.mcp_servers_json)
        mcp_registry = McpToolRegistry(mcp_specs, audit=audit)
        if mcp_specs:
            await mcp_registry.connect_all()
        app.state.mcp_registry = mcp_registry
        persona_registry = PersonaRegistry(
            load_persona_specs(resolved.agent_personas_json)
        )
        app.state.persona_registry = persona_registry
        embed_client: HttpEmbeddingClient | None = None
        if resolved.embedding_model.strip():
            embed_key = (
                resolved.embedding_api_key
                if resolved.embedding_api_key.get_secret_value().strip()
                else resolved.llm_api_key
            )
            embed_base = resolved.embedding_base_url.strip() or resolved.llm_base_url
            embed_client = HttpEmbeddingClient(
                api_key=embed_key,
                base_url=embed_base,
                model=resolved.embedding_model,
            )
        rag_retriever = HybridRetriever(embedder=embed_client)
        app.state.rag_retriever = rag_retriever
        tool_agent: ControlledToolAgent | None = None
        if resolved.agent_tool_calling_enabled:
            buyer_ctx_provider = SessionContextProvider(
                learning_store=learning_store,
                store=session_store,
                tracker=item_tracker,
                item_lookup=chat_channel.get_item_info,
            )
            builtin_tools = build_builtin_tools(
                get_rules=lambda: cast(ReplyRules, app.state.rules),
                machine=machine,
                items_kb=items_kb,
                buyer_context=buyer_ctx_provider,
                learning_store=learning_store,
                notifier=combined_notifier,
                retriever=rag_retriever,
            )
            tool_agent = ControlledToolAgent(
                model=LLMClientToolModel(agent_llm),
                base_system_prompt=build_system_prompt(rules),
                tools=(*builtin_tools, *mcp_registry.tools()),
                audit=audit,
                max_steps=max(1, resolved.agent_tool_max_steps),
                persona_registry=persona_registry,
            )
        app.state.tool_agent = tool_agent
        app.state.agent = SupportAgent(
            settings=resolved,
            channel=chat_channel,
            store=session_store,
            machine=machine,
            rules=rules,
            llm=fast_llm,
            audit=audit,
            notifier=combined_notifier,
            reporter=reply_reporter,
            item_tracker=item_tracker,
            items_kb=items_kb,
            playbook=playbook,
            journal=recorder,
            learning_store=learning_store,
            monitor=monitor_service,
            rate_limiter=rate_limiter,
            trace_store=trace_store,
            tool_agent=tool_agent,
            persona_registry=persona_registry,
            vision_llm=vision_llm,
        )
        # 入站消息流 -> 管线；统一由 AdapterManager 启停（单条失败不影响后续）
        xianyu_slot = BackgroundTaskSlot(
            lambda: (
                InboundWorker(
                    channel=chat_channel, agent=app.state.agent, audit=audit, items=items_kb
                ).run(),
                None,
            ),
            name="xianyu-inbound-worker",
        )
        app.state.xianyu_slot = xianyu_slot
        # 每日总结任务：睡到下一个 DAILY_SUMMARY_AT 再跑；关闭学习开关则不启动
        if summary_job is not None:
            summary_job.start()
        # WebSocket 事件接入（无公网回调地址时使用）；不开启则只用 webhook 路由
        qq_slot: BackgroundTaskSlot | None = None
        if resolved.qq_ws_enabled:
            if qq_runtime is None:
                raise ConfigError(
                    "QQ_WS_ENABLED=true 但 QQ Bot 未配置"
                    "（需要 QQ_BOT_APPID / QQ_BOT_SECRET / QQ_TARGET_GROUP_OPENID）"
                )
            qq_rt = qq_runtime

            def _make_qq_ws_worker() -> tuple[Any, Callable[[], None]]:
                worker = QQWebSocketWorker(
                    gateway=QQGateway(
                        token_provider=qq_rt.token_manager,
                        url=resolved.qq_ws_url,
                        intents=resolved.qq_ws_intents,
                        audit=audit,
                    ),
                    runtime=qq_rt,
                    audit=audit,
                    pipeline=cast(
                        UnifiedPipeline | None,
                        getattr(app.state, "unified_pipeline", None),
                    ),
                )
                # 暴露连接状态给 /api/qq/status（只读观测字段）
                qq_rt.gateway = worker.gateway
                return worker.run(), worker.stop

            qq_slot = BackgroundTaskSlot(_make_qq_ws_worker, name="qq-ws-worker")
        app.state.qq_slot = qq_slot

        async def _xianyu_send(target_id: str, text: str, _target_type: str) -> None:
            await chat_channel.send_to(target_id, text)

        adapter_manager = build_default_adapter_manager(
            audit=audit,
            xianyu_backend=resolved.xianyu_backend,
            xianyu_send=_xianyu_send,
            xianyu_start=xianyu_slot.start,
            xianyu_stop=xianyu_slot.stop,
            qq_configured=qq_runtime is not None,
            qq_send=(
                make_qq_send(qq_runtime.client, qq_runtime.group_openid)
                if qq_runtime is not None
                else None
            ),
            qq_start=qq_slot.start if qq_slot is not None else None,
            qq_stop=qq_slot.stop if qq_slot is not None else None,
            wecom_configured=wecom_runtime is not None,
            wecom_send=(
                make_wecom_send(
                    wecom_runtime.client,
                    wecom_runtime.target_chat_id,
                    resolved.wecom_admin_ids,
                )
                if wecom_runtime is not None
                else None
            ),
            wecom_start=wecom_runtime.start if wecom_runtime is not None else None,
            wecom_stop=wecom_runtime.stop_inbound if wecom_runtime is not None else None,
            wechat_configured=wechat_runtime is not None,
            wechat_send=(
                make_wechat_send(wechat_runtime.client, wechat_runtime.targets)
                if wechat_runtime is not None
                else None
            ),
            wechat_start=wechat_slot.start if wechat_slot is not None else None,
            wechat_stop=wechat_slot.stop if wechat_slot is not None else None,
        )
        await adapter_manager.start_adapter("xianyu_default", record_audit=False)
        if qq_runtime is not None:
            await adapter_manager.start_adapter("qq_default", record_audit=False)
        if wecom_runtime is not None:
            await adapter_manager.start_adapter("wecom_default", record_audit=False)
        if wechat_runtime is not None:
            await adapter_manager.start_adapter("wechat_default", record_audit=False)
        app.state.adapter_manager = adapter_manager
        app.state.login_lock = asyncio.Lock()
        sync = (
            XianyuSync(chat_channel, items_kb, machine, learning_store, audit)
            if isinstance(chat_channel, PyxianyuChannel)
            else None
        )
        app.state.xianyu_sync = sync
        if sync:
            sync.start()
        pipeline_agent: ControlledToolAgent | SingleTurnAgentRunner = (
            tool_agent
            if tool_agent is not None
            else SingleTurnAgentRunner(
                llm=llm_client,
                base_system_prompt=build_system_prompt(rules),
                persona_registry=persona_registry,
            )
        )
        plugin_registry = PluginRegistry(audit=audit)
        app.state.plugin_registry = plugin_registry
        unified_pipeline = UnifiedPipeline(
            adapters=adapter_manager,
            agent=pipeline_agent,
            guard_check=lambda text: check_reply(text, max_chars=resolved.max_reply_chars),
            audit=audit,
            traces=trace_store,
            plugins=plugin_registry,
        )
        app.state.pipeline_agent = pipeline_agent
        app.state.unified_pipeline = unified_pipeline
        scheduler = UmoScheduler(adapters=adapter_manager, audit=audit)
        scheduler.start()
        app.state.scheduler = scheduler
        if wecom_runtime is not None and wecom_runtime.worker is not None:
            wecom_runtime.worker.set_pipeline(unified_pipeline)
        try:
            yield
        finally:
            if sync:
                await sync.stop()
            await scheduler.stop()
            await adapter_manager.stop_all(record_audit=False)
            job = getattr(app.state, "summary_job", None)
            if isinstance(job, DailySummaryJob):
                await job.stop()
            await chat_channel.close()
            if qq_runtime is not None:
                await qq_runtime.aclose()
            if wecom_runtime is not None:
                await wecom_runtime.aclose()
            if wechat_runtime is not None:
                await wechat_runtime.aclose()
            if isinstance(reply_reporter, ReplyReportAggregator):
                await reply_reporter.aclose()
            await mcp_registry.aclose()
            if embed_client is not None:
                await embed_client.aclose()
            aclose = getattr(llm_client, "aclose", None)
            if callable(aclose):
                await aclose()

    app = FastAPI(title="xianyu-custom-agent", version="0.1.0", lifespan=lifespan)
    _install_api_auth(app, resolved)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        if request.url.path == "/api/xianyu/login":
            # 默认 422 响应包含原始 input，登录凭据必须隐藏。
            return JSONResponse(status_code=422, content={"detail": "登录数据格式错误"})
        return await request_validation_exception_handler(request, exc)

    def _agent(request: Request) -> SupportAgent:
        return cast(SupportAgent, request.app.state.agent)

    def _machine(request: Request) -> SessionMachine:
        return cast(SessionMachine, request.app.state.machine)

    def _qq(request: Request) -> QQRuntime | None:
        return cast(QQRuntime | None, getattr(request.app.state, "qq", None))

    def _wecom(request: Request) -> WecomRuntime | None:
        return cast(WecomRuntime | None, getattr(request.app.state, "wecom", None))

    def _wechat(request: Request) -> WechatRuntime | None:
        return cast(WechatRuntime | None, getattr(request.app.state, "wechat", None))

    def _learning_store(request: Request) -> LearningStore:
        store = getattr(request.app.state, "learning_store", None)
        if not isinstance(store, LearningStore):
            raise HTTPException(status_code=503, detail="学习模块未启用")
        return store

    def _profile_view(profile: BuyerProfile, now: datetime) -> ProfileView:
        days = profile.days_since_received(now)
        return ProfileView(
            buyer_id=profile.buyer_id,
            nick=profile.nick,
            message_count=profile.message_count,
            customizations=profile.customizations,
            human_replies=profile.human_replies,
            key_points=list(profile.key_points),
            last_seen=profile.last_seen,
            received_at=profile.received_at,
            days_since_received=days,
            deletable=days is not None and days >= 7,
            item_ids=list(profile.item_ids),
            order_count=len(profile.orders),
            image_count=len(profile.images),
        )

    # ------------------------------------------------------------- 路由
    @app.get("/healthz")
    async def healthz(request: Request) -> HealthResponse:
        rules = cast(ReplyRules, request.app.state.rules)
        registry = _registry(request)
        return HealthResponse(
            status="ok",
            rules_sha256=rules.sha256,
            session_backend=resolved.session_backend,
            xianyu_backend=resolved.xianyu_backend,
            llm_active=registry.active_name if registry is not None else "injected",
            qq_configured=_qq(request) is not None,
            wecom_configured=_wecom(request) is not None,
            wechat_configured=_wechat(request) is not None,
            learning_enabled=resolved.learning_enabled,
        )

    @app.get("/api/llm/providers")
    async def list_llm_providers(request: Request) -> ProvidersResponse:
        registry = _registry(request)
        if registry is None:
            return ProvidersResponse(active="injected", providers=[])
        return _providers_view(registry)

    @app.post("/api/llm/switch")
    async def switch_llm_provider(request: Request, payload: SwitchRequest) -> ProvidersResponse:
        registry = _registry(request)
        if registry is None:
            raise HTTPException(status_code=409, detail="当前使用注入的 LLM 客户端，无法切换供应商")
        try:
            registry.activate(payload.name)
        except ConfigError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return _providers_view(registry)

    @app.post("/api/llm/test")
    async def test_llm_provider(request: Request, payload: LlmTestRequest) -> LlmTestResponse:
        registry = _registry(request)
        if registry is None:
            raise HTTPException(status_code=409, detail="当前使用注入的 LLM 客户端，无法测试供应商")
        key = payload.name.strip()
        try:
            ok, latency_ms, detail = await registry.test_provider(key)
        except ConfigError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        model = next((item.model for item in registry.status() if item.name == key), "")
        return LlmTestResponse(
            ok=ok,
            name=key,
            model=model,
            latency_ms=latency_ms,
            detail=detail,
        )

    @app.get("/api/qq/status")
    async def qq_status(request: Request) -> QQStatusView:
        runtime = _qq(request)
        gateway = runtime.gateway if runtime is not None else None
        return QQStatusView(
            configured=runtime is not None,
            api_base=resolved.qq_api_base,
            group_configured=bool(resolved.qq_target_group_openid.strip()),
            admin_count=len(resolved.qq_admin_ids),
            commands_ready=runtime is not None
            and (runtime.dispatcher.allow_all_members or runtime.dispatcher.admin_count > 0),
            ws_enabled=resolved.qq_ws_enabled,
            ws_connected=bool(gateway is not None and gateway.connected),
            last_ws_event_at=gateway.last_event_at if gateway is not None else None,
            last_ws_error=gateway.last_error if gateway is not None else None,
        )

    @app.get("/api/wecom/status")
    async def wecom_status(request: Request) -> WecomStatusView:
        runtime = _wecom(request)
        gateway = runtime.gateway if runtime is not None else None
        bot_configured = resolved.wecom_bot_configured
        ws_bot_configured = bool(
            resolved.wecom_bot_id.strip() and resolved.wecom_bot_secret.get_secret_value().strip()
        )
        webhook_configured = bool(resolved.wecom_webhook_url.get_secret_value().strip())
        callback_configured = resolved.wecom_callback_configured
        ws_active = ws_bot_configured and resolved.wecom_ws_enabled
        commands_enabled = ws_active or callback_configured
        if ws_active:
            transport = "websocket"
        elif callback_configured:
            transport = "callback"
        elif webhook_configured:
            transport = "webhook"
        else:
            transport = "disabled"
        return WecomStatusView(
            configured=runtime is not None,
            bot_configured=bot_configured,
            webhook_configured=webhook_configured,
            callback_configured=callback_configured,
            target_chat_configured=bool(resolved.wecom_target_chat_id.strip()),
            admin_count=len(resolved.wecom_admin_ids),
            commands_ready=commands_enabled
            and (resolved.wecom_allow_all_group_members or bool(resolved.wecom_admin_ids)),
            ws_enabled=resolved.wecom_ws_enabled,
            ws_connected=bool(gateway is not None and gateway.connected),
            last_ws_event_at=gateway.last_event_at if gateway is not None else None,
            last_ws_error=gateway.last_error if gateway is not None else None,
            notify_transport=resolved.wecom_notify_transport,
            transport=transport,
        )

    @app.get("/api/wechat/status")
    async def wechat_status(request: Request) -> WechatStatusView:
        """个人微信桥接状态；不返回 token、二维码或联系人标识。"""
        runtime = _wechat(request)
        if runtime is None:
            return WechatStatusView(configured=False)
        bridge_status = await runtime.status()
        return WechatStatusView(
            configured=True,
            notify_target_count=len(runtime.targets),
            logged_in=bridge_status.logged_in,
            ready=bridge_status.ready,
            last_error=bridge_status.error,
            commands_ready=runtime.commands_ready,
            admin_count=len(resolved.wechat_admin_ids),
        )

    @app.get("/api/wecom/events", response_model=None)
    async def wecom_events_verify(
        request: Request,
        msg_signature: str = "",
        timestamp: str = "",
        nonce: str = "",
        echostr: str = "",
    ) -> PlainTextResponse:
        """企业微信 URL 回调地址校验（GET）。"""
        runtime = _wecom(request)
        if runtime is None or runtime.callback_crypto is None:
            raise HTTPException(
                status_code=409,
                detail=(
                    "企业微信 URL 回调未配置"
                    "（WECOM_CALLBACK_TOKEN / WECOM_CALLBACK_ENCODING_AES_KEY）"
                ),
            )
        audit = cast(AuditSink, request.app.state.audit)
        if not msg_signature or not timestamp or not nonce or not echostr:
            raise HTTPException(status_code=400, detail="回调校验参数缺失")
        crypto = runtime.callback_crypto
        if not crypto.verify(timestamp, nonce, echostr, msg_signature):
            audit.write(
                AuditEntry(
                    event="wecom.webhook.signature_denied",
                    actor="wecom.callback",
                    summary="GET 回调签名校验失败",
                    result="denied",
                )
            )
            raise HTTPException(status_code=401, detail="回调签名校验失败")
        try:
            plain = crypto.decrypt(echostr)
        except ValueError as exc:
            audit.write(
                AuditEntry(
                    event="wecom.webhook.signature_denied",
                    actor="wecom.callback",
                    summary=f"echostr 解密失败: {exc}"[:160],
                    result="denied",
                )
            )
            raise HTTPException(status_code=401, detail="回调密文解密失败") from exc
        audit.write(
            AuditEntry(
                event="wecom.webhook.validation",
                actor="wecom.callback",
                summary="URL 回调地址校验通过",
                result="ok",
            )
        )
        return PlainTextResponse(content=plain)

    @app.post("/api/wecom/events", response_model=None)
    async def wecom_events(
        request: Request,
        msg_signature: str = "",
        timestamp: str = "",
        nonce: str = "",
    ) -> dict[str, Any]:
        """企业微信 URL 回调事件入口（POST，Token 签名 + AES-256-CBC 加解密）。"""
        runtime = _wecom(request)
        if runtime is None or runtime.callback_crypto is None or runtime.dispatcher is None:
            raise HTTPException(
                status_code=409,
                detail=(
                    "企业微信 URL 回调未配置"
                    "（WECOM_CALLBACK_TOKEN / WECOM_CALLBACK_ENCODING_AES_KEY）"
                ),
            )
        audit = cast(AuditSink, request.app.state.audit)
        try:
            body = await request.json()
        except Exception as exc:
            raise HTTPException(status_code=400, detail="回调请求体不是合法 JSON") from exc
        encrypt_b64 = body.get("encrypt") if isinstance(body, dict) else None
        if not isinstance(encrypt_b64, str) or not encrypt_b64.strip():
            raise HTTPException(status_code=400, detail="缺少 encrypt 字段")
        crypto = runtime.callback_crypto
        if not crypto.verify(timestamp, nonce, encrypt_b64, msg_signature):
            audit.write(
                AuditEntry(
                    event="wecom.webhook.signature_denied",
                    actor="wecom.callback",
                    summary="POST 回调签名校验失败",
                    result="denied",
                )
            )
            raise HTTPException(status_code=401, detail="回调签名校验失败")
        try:
            decrypted_text = crypto.decrypt(encrypt_b64)
            decoded = json.loads(decrypted_text)
        except Exception as exc:
            audit.write(
                AuditEntry(
                    event="wecom.webhook.signature_denied",
                    actor="wecom.callback",
                    summary=f"POST 回调解密失败: {type(exc).__name__}",
                    result="denied",
                )
            )
            raise HTTPException(status_code=401, detail="回调密文解密失败") from exc
        if not isinstance(decoded, dict):
            return {"errcode": 0, "errmsg": "ok"}

        frame_payload: dict[str, Any]
        if "cmd" in decoded and "body" in decoded:
            frame_payload = decoded
        else:
            frame_payload = {
                "cmd": "aibot_msg_callback",
                "headers": {"req_id": str(decoded.get("msgid") or "")},
                "body": decoded,
            }
        event = parse_wecom_message(
            frame_payload,
            target_chat_id=runtime.target_chat_id,
            bot_id=runtime.bot_id,
        )
        if event is None:
            return {"errcode": 0, "errmsg": "ok"}
        dispatcher = runtime.dispatcher
        pipeline = cast(
            UnifiedPipeline | None, getattr(request.app.state, "unified_pipeline", None)
        )
        if pipeline is not None:
            unified = await pipeline.dispatch_channel(
                replace(event, instance_id="wecom_default"),
                handler=lambda ev: _dispatch_wecom_command(dispatcher, ev),
            )
            if unified.status is UnifiedStatus.ADAPTER_STOPPED:
                return {"errcode": 0, "errmsg": "ok"}
            reply_text = unified.reply
        else:
            reply_text = (await dispatcher.handle(event)).reply
        if reply_text:
            reply_payload = json.dumps(
                {
                    "msgtype": "stream",
                    "stream": {
                        "id": event.event_id,
                        "finish": True,
                        "content": reply_text,
                    },
                },
                ensure_ascii=False,
            )
            return crypto.encrypt(reply_payload, timestamp=timestamp, nonce=nonce)
        return {"errcode": 0, "errmsg": "ok"}

    @app.post("/api/qq/events", response_model=None)
    async def qq_events(
        request: Request, payload: QQWebhookEvent
    ) -> QQEventResponse | QQValidationResponse:
        """QQ 事件回调（webhook 接入方式）.

        - op=13 回调地址校验：仅在配置了 `QQ_VALIDATION_TOKEN` 且调用方携带同一
          一次性令牌时签名返回；未配置时拒绝，避免把服务当签名预言机；
        - 事件推送：校验 `X-Signature-Ed25519`（十六进制签名）与
          `X-Signature-Timestamp`（签名体 = timestamp + 原始 body）及其新鲜度，
          校验失败返回 401 并审计；同一签名事件重放会被拒绝；
        - 通过后才进入白名单 / 目标群等业务约束。
        """
        runtime = _qq(request)
        if runtime is None:
            raise HTTPException(
                status_code=409,
                detail="QQ Bot 未配置（QQ_BOT_APPID / QQ_BOT_SECRET / QQ_TARGET_GROUP_OPENID）",
            )

        audit = cast(AuditSink, request.app.state.audit)
        secret = resolved.qq_bot_secret.get_secret_value()
        if payload.op == VALIDATION_OP:
            expected_validation = resolved.qq_validation_token.get_secret_value().strip()
            provided_validation = (
                request.query_params.get("validation_token", "").strip()
                or request.headers.get("X-Xianyu-Validation-Token", "").strip()
            )
            if not expected_validation or not provided_validation or not hmac.compare_digest(
                provided_validation, expected_validation
            ):
                audit.write(
                    AuditEntry(
                        event="qq.webhook.validation_denied",
                        actor="qq",
                        summary="op=13 校验令牌未配置或不匹配，已拒绝",
                        result="denied",
                    )
                )
                raise HTTPException(status_code=403, detail="回调校验令牌无效")
            data = payload.d or {}
            plain_token = data.get("plain_token")
            event_ts = data.get("event_ts")
            if not isinstance(plain_token, str) or not isinstance(event_ts, str) or not plain_token:
                audit.write(
                    AuditEntry(
                        event="qq.webhook.validation",
                        actor="qq",
                        summary="回调地址校验事件缺少 plain_token / event_ts",
                        result="invalid",
                    )
                )
                raise HTTPException(status_code=400, detail="回调校验参数缺失")
            try:
                signature = sign_validation(secret, plain_token=plain_token, event_ts=event_ts)
            except ValueError as exc:
                raise HTTPException(status_code=500, detail="QQ Bot Secret 配置无效") from exc
            audit.write(
                AuditEntry(
                    event="qq.webhook.validation",
                    actor="qq",
                    summary="已响应回调地址校验（op=13）",
                    result="ok",
                )
            )
            return QQValidationResponse(plain_token=plain_token, signature=signature)

        signature_hex = request.headers.get("X-Signature-Ed25519", "")
        timestamp = request.headers.get("X-Signature-Timestamp", "")
        raw_body = await request.body()
        if not verify_event_signature(
            secret,
            body=raw_body,
            signature_hex=signature_hex,
            timestamp=timestamp,
            max_skew_seconds=resolved.qq_webhook_max_skew_seconds,
        ):
            audit.write(
                AuditEntry(
                    event="qq.webhook.signature_denied",
                    actor="qq",
                    summary="webhook 签名校验失败，已拒绝",
                    result="denied",
                )
            )
            raise HTTPException(status_code=401, detail="webhook 签名校验失败")

        replay_key = f"{timestamp}:{signature_hex}"
        existing_replay = getattr(request.app.state, "qq_webhook_seen", None)
        if isinstance(existing_replay, set):
            seen_replay: set[str] = existing_replay
        else:
            seen_replay = set()
            request.app.state.qq_webhook_seen = seen_replay
        if replay_key in seen_replay:
            audit.write(
                AuditEntry(
                    event="qq.webhook.replay_denied",
                    actor="qq",
                    summary="重复的已签名 webhook 请求，已拒绝",
                    result="denied",
                )
            )
            raise HTTPException(status_code=409, detail="重复的 webhook 请求")
        seen_replay.add(replay_key)
        if len(seen_replay) > 1024:
            seen_replay.pop()

        return await handle_event(
            runtime=runtime,
            audit=audit,
            payload=payload,
            pipeline=cast(
                UnifiedPipeline | None, getattr(request.app.state, "unified_pipeline", None)
            ),
        )

    @app.get("/api/alerts")
    async def read_alerts(
        request: Request,
        limit: int = 50,
        kind: AlertKind | None = None,
        include_system: bool = False,
    ) -> AlertsResponse:
        """捞人/告警记录（桌面端页面 3）：从审计流水派生，按时间倒序.

        `kind` 取 escalation / customization / alert / system；默认不返回 system。
        """
        count, alerts = build_alerts(
            _audit_entries(request),
            kind=kind,
            include_system=include_system,
            limit=limit,
        )
        return AlertsResponse(count=count, alerts=[_alert_view(item) for item in alerts])

    @app.get("/api/monitor/overview")
    async def monitor_overview(request: Request, days: int = 7) -> MonitorOverviewResponse:
        """运营总览只读聚合（基于本地审计日志、会话、客户档案与商品资料）。"""
        audit = cast(AuditSink, request.app.state.audit)
        reader = getattr(audit, "read_all", None)
        entries = list(reader()) if callable(reader) else []
        machine = cast(SessionMachine, request.app.state.machine)
        sessions = await machine.list_sessions()
        learning_store = _learning_store(request)
        profiles = list(learning_store.load_profiles().values())
        playbook_entries = learning_store.load_playbook()
        items = cast(ItemKnowledgeStore, request.app.state.items_kb).list_items()
        snapshot = build_overview_snapshot(
            entries=entries,
            sessions=sessions,
            profiles=profiles,
            playbook_entries=playbook_entries,
            items=items,
            days=max(OVERVIEW_MIN_DAYS, min(days, OVERVIEW_MAX_DAYS)),
        )
        return MonitorOverviewResponse(
            days=snapshot.days,
            generated_at=snapshot.generated_at,
            data_note=snapshot.data_note,
            sessions=SessionSummaryView(
                total=snapshot.sessions.total,
                auto=snapshot.sessions.auto,
                paused=snapshot.sessions.paused,
                closed=snapshot.sessions.closed,
            ),
            customers=CustomerSummaryView(
                total_profiles=snapshot.customers.total_profiles,
                with_customization=snapshot.customers.with_customization,
                received=snapshot.customers.received,
                deletable=snapshot.customers.deletable,
                playbook_entries=snapshot.customers.playbook_entries,
                total_playbook_hits=snapshot.customers.total_playbook_hits,
            ),
            today=DailyStatView(
                date=snapshot.today.date,
                inbound_messages=snapshot.today.inbound_messages,
                auto_replies=snapshot.today.auto_replies,
                customizations=snapshot.today.customizations,
                escalations=snapshot.today.escalations,
                rate_limited=snapshot.today.rate_limited,
                alerts=snapshot.today.alerts,
            ),
            window_totals=DailyStatView(
                date=snapshot.window_totals.date,
                inbound_messages=snapshot.window_totals.inbound_messages,
                auto_replies=snapshot.window_totals.auto_replies,
                customizations=snapshot.window_totals.customizations,
                escalations=snapshot.window_totals.escalations,
                rate_limited=snapshot.window_totals.rate_limited,
                alerts=snapshot.window_totals.alerts,
            ),
            auto_reply_rate=snapshot.auto_reply_rate,
            daily=[
                DailyStatView(
                    date=row.date,
                    inbound_messages=row.inbound_messages,
                    auto_replies=row.auto_replies,
                    customizations=row.customizations,
                    escalations=row.escalations,
                    rate_limited=row.rate_limited,
                    alerts=row.alerts,
                )
                for row in snapshot.daily
            ],
            escalation_reasons=[
                ReasonCountView(reason=row.reason, count=row.count)
                for row in snapshot.escalation_reasons
            ],
            channels=[
                ChannelMetricsView(
                    channel=row.channel,
                    notify_ok=row.notify_ok,
                    notify_failed=row.notify_failed,
                    commands=row.commands,
                    chat_answers=row.chat_answers,
                    nl_confirmed=row.nl_confirmed,
                    conflicts=row.conflicts,
                )
                for row in snapshot.channels
            ],
            hot_items=[
                HotItemStatView(
                    item_id=row.item_id,
                    title=row.title,
                    buyer_count=row.buyer_count,
                    has_notes=row.has_notes,
                    image_count=row.image_count,
                )
                for row in snapshot.hot_items
            ],
        )

    @app.get("/api/monitor/questions")
    async def monitor_questions(
        request: Request,
        days: int = 7,
        limit: int = 20,
        item_id: str | None = None,
    ) -> MonitorQuestionsResponse:
        """高频问题聚合（只读）：从本地互动流水统计买家提问，反挖规则/商品详情缺口.

        `days` 钳制到 [1, 30]，`limit` 钳制到 [1, 100]；传入 `item_id` 时附带检查
        商品详情是否覆盖对应主题（拿不到详情则 `item_found=false`，不编造字段）。
        """
        store = _learning_store(request)
        rules = cast(ReplyRules, request.app.state.rules)
        item_text: str | None = None
        item_found: bool | None = None
        if item_id:
            item = await request.app.state.channel.get_item_info(item_id)
            item_found = item is not None
            if item is not None:
                parts = [
                    item.title,
                    item.description,
                    item.condition,
                    item.price,
                    *item.attributes.keys(),
                    *item.attributes.values(),
                    *item.image_urls,
                ]
                item_text = "\n".join(part for part in parts if part)
        report = build_question_report(
            store,
            days=max(1, min(days, MONITOR_MAX_DAYS)),
            limit=max(1, min(limit, MONITOR_MAX_LIMIT)),
            rules_text=rules.text,
            item_text=item_text,
            now=datetime.now(),
        )
        return MonitorQuestionsResponse(
            days=report.days,
            scanned_messages=report.scanned_messages,
            question_messages=report.question_messages,
            questions=[
                MonitorQuestionView(
                    question=item.question,
                    count=item.count,
                    buyer_count=item.buyer_count,
                    last_seen=item.last_seen,
                    topics=list(item.topics),
                )
                for item in report.questions
            ],
            topics=[
                MonitorTopicView(
                    topic=stat.topic,
                    question_count=stat.question_count,
                    rules_covered=stat.rules_covered,
                    item_covered=stat.item_covered,
                    gap=stat.gap,
                )
                for stat in report.topics
            ],
            gaps=[
                MonitorTopicView(
                    topic=stat.topic,
                    question_count=stat.question_count,
                    rules_covered=stat.rules_covered,
                    item_covered=stat.item_covered,
                    gap=stat.gap,
                )
                for stat in report.gaps
            ],
            item_id=item_id or None,
            item_found=item_found,
            generated_at=report.generated_at,
        )

    def _items_kb(request: Request) -> ItemKnowledgeStore:
        return cast(ItemKnowledgeStore, request.app.state.items_kb)

    def _image_view(image: ItemImageRecord) -> ItemImageView:
        return ItemImageView(
            image_id=image.image_id,
            filename=image.filename,
            mime_type=image.mime_type,
            send_note=image.send_note,
            public_url=image.public_url,
            created_at=image.created_at,
        )

    def _item_detail_view(record: ItemKnowledgeRecord) -> ItemKnowledgeDetailView:
        return ItemKnowledgeDetailView(
            item_id=record.item_id,
            title=record.title,
            description=record.description,
            price=record.price,
            condition=record.condition,
            attributes=dict(record.attributes),
            source_image_urls=list(record.source_image_urls),
            notes=record.notes,
            aliases=list(record.aliases),
            images=[_image_view(img) for img in record.images],
            updated_at=record.updated_at,
        )

    @app.get("/api/items")
    async def list_items(request: Request) -> ItemKnowledgeListResponse:
        """已抓取 / 已登记的本地商品清单（桌面端商品资料看板左侧列表）。"""
        records = _items_kb(request).list_items()
        return ItemKnowledgeListResponse(
            count=len(records),
            items=[
                ItemKnowledgeSummaryView(
                    item_id=rec.item_id,
                    title=rec.title,
                    price=rec.price,
                    has_notes=bool(rec.notes.strip()),
                    aliases=list(rec.aliases),
                    image_count=len(rec.images),
                    updated_at=rec.updated_at,
                )
                for rec in records
            ],
        )

    @app.get("/api/items/{item_id}")
    async def get_item(request: Request, item_id: str) -> ItemView:
        """商品详情只读（桌面端页面 5）：通道拿不到时 404，绝不编造字段."""
        item = await request.app.state.channel.get_item_info(item_id)
        if item is None:
            raise HTTPException(status_code=404, detail="未找到该商品详情")
        _items_kb(request).upsert_snapshot(item)
        return ItemView(
            item_id=item.item_id,
            title=item.title,
            description=item.description,
            price=item.price,
            condition=item.condition,
            attributes=dict(item.attributes),
            image_urls=list(item.image_urls),
        )

    @app.post("/api/items/{item_id}/sync")
    async def sync_item_snapshot(request: Request, item_id: str) -> ItemKnowledgeDetailView:
        """从闲鱼通道主动拉取商品详情并写入本地商品资料库（保留已有文字与图片）。"""
        item = await request.app.state.channel.get_item_info(item_id)
        if item is None:
            raise HTTPException(status_code=404, detail="未从闲鱼通道获取到该商品详情")
        try:
            record = _items_kb(request).upsert_snapshot(item)
        except ItemKnowledgeError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return _item_detail_view(record)

    @app.get("/api/items/{item_id}/knowledge")
    async def get_item_knowledge(request: Request, item_id: str) -> ItemKnowledgeDetailView:
        """读取商品完整资料（闲鱼快照 + 补充文字 + 别名 + 图片清单）。"""
        record = _items_kb(request).get_item(item_id)
        if record is None:
            raise HTTPException(status_code=404, detail="尚未登记该商品资料")
        return _item_detail_view(record)

    @app.put("/api/items/{item_id}/knowledge")
    async def save_item_knowledge(
        request: Request, item_id: str, payload: SaveItemKnowledgeRequest
    ) -> ItemKnowledgeDetailView:
        """保存或新建商品补充文字与识别别名；下一次 Agent 回复即自动调取。"""
        try:
            record = _items_kb(request).save_knowledge(
                item_id,
                notes=payload.notes,
                aliases=payload.aliases,
                title=payload.title,
            )
        except ItemKnowledgeError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return _item_detail_view(record)

    @app.post("/api/items/{item_id}/images")
    async def upload_item_image(
        request: Request, item_id: str, payload: UploadItemImageRequest
    ) -> ItemImageView:
        """上传商品补充图片并绑定发送说明（JSON base64，零新增后端依赖）。"""
        raw_b64 = payload.content_base64.strip()
        if "," in raw_b64 and raw_b64.startswith("data:"):
            raw_b64 = raw_b64.split(",", 1)[1]
        try:
            data = base64.b64decode(raw_b64, validate=True)
        except (ValueError, binascii.Error) as exc:
            raise HTTPException(status_code=400, detail="图片 base64 编码不合法") from exc
        try:
            image = _items_kb(request).add_image(
                item_id,
                data=data,
                mime_type=payload.mime_type,
                send_note=payload.send_note,
                public_url=payload.public_url,
            )
        except ItemKnowledgeError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return _image_view(image)

    @app.get("/api/items/{item_id}/images/{image_id}")
    async def get_item_image(request: Request, item_id: str, image_id: str) -> FileResponse:
        """读取已上传的商品图片供看板预览。"""
        found = _items_kb(request).get_image_file(item_id, image_id)
        if found is None:
            raise HTTPException(status_code=404, detail="未找到该商品图片")
        path, image = found
        return FileResponse(path, media_type=image.mime_type)

    @app.delete("/api/items/{item_id}/images/{image_id}")
    async def delete_item_image(
        request: Request, item_id: str, image_id: str
    ) -> DeleteItemImageResponse:
        """删除某张商品补充图片。"""
        deleted = _items_kb(request).delete_image(item_id, image_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="未找到该商品图片")
        return DeleteItemImageResponse(item_id=item_id, image_id=image_id, deleted=True)

    @app.post("/api/rules/reload")
    async def reload_rules(request: Request) -> RulesReloadResponse:
        """重新加载 agent/reply-rules.md（桌面端页面 5）：下一次生成即生效."""
        rules: ReplyRules = load_reply_rules(resolved.reply_rules_path)
        request.app.state.rules = rules
        _agent(request).replace_rules(rules)
        active_tool_agent = getattr(request.app.state, "tool_agent", None)
        if isinstance(active_tool_agent, ControlledToolAgent):
            active_tool_agent.replace_base_system_prompt(build_system_prompt(rules))
        active_pipeline_agent = getattr(request.app.state, "pipeline_agent", None)
        if active_pipeline_agent is not None and active_pipeline_agent is not active_tool_agent:
            replace_prompt = getattr(active_pipeline_agent, "replace_base_system_prompt", None)
            if callable(replace_prompt):
                replace_prompt(build_system_prompt(rules))
        chat_responder_now = getattr(request.app.state, "chat_responder", None)
        if isinstance(chat_responder_now, GroupChatResponder):
            chat_responder_now.replace_rules(rules)
        logger.info("回复规则已重载 sha=%s", rules.sha256)
        return RulesReloadResponse(
            sha256=rules.sha256, loaded_at=rules.loaded_at, path=str(rules.path)
        )

    async def _sync(request: Request, kind: Kind) -> SyncResult:
        sync: XianyuSync | None = request.app.state.xianyu_sync
        if sync is None or not sync.channel.configured:
            raise HTTPException(status_code=409, detail="请先登录并切换到真实闲鱼通道")
        if kind == "conversations" and not sync.channel.connected:
            raise HTTPException(status_code=409, detail="闲鱼连接尚未就绪")
        try:
            progress = await sync.run(kind)
            return SyncResult(count=progress.count, failed=progress.failed)
        except TimeoutError:
            raise HTTPException(status_code=504, detail="同步超时，请稍后重试") from None
        except Exception:
            raise HTTPException(status_code=502, detail="同步失败，请检查登录态和网络") from None

    @app.post("/api/items/sync-all", response_model_exclude_defaults=True)
    async def sync_items(request: Request) -> SyncResult:
        return await _sync(request, "items")

    @app.post("/api/xianyu/sync-conversations", response_model_exclude_defaults=True)
    async def sync_conversations(request: Request) -> SyncResult:
        return await _sync(request, "conversations")

    async def _disconnect(request: Request) -> None:
        await _adapter_manager(request).stop_adapter("xianyu_default")
        sync: XianyuSync | None = request.app.state.xianyu_sync
        if sync:
            await sync.stop()
        await request.app.state.channel.close()

    @app.post("/api/xianyu/login")
    async def xianyu_login(request: Request, payload: XianyuLoginRequest) -> XianyuLoginResponse:
        async with request.app.state.login_lock:
            return await _login(request, payload)

    async def _login(request: Request, payload: XianyuLoginRequest) -> XianyuLoginResponse:
        """首次登录/换 Cookie（桌面端页面 1）：校验通过后写入系统钥匙串.

        真实通道在保存成功后尝试重连；Cookie 只进钥匙串，不回显、不落盘。
        """
        try:
            store = _secret_store(request)
        except CredentialStoreError as exc:
            return XianyuLoginResponse(ok=False, message=f"无法访问系统钥匙串：{exc}")
        outcome: LoginOutcome = await login_with_cookie(
            payload.cookie,
            store=store,
            validator=xianyu_validator,
            cookie_ttl_hours=resolved.xianyu_cookie_ttl_hours,
        )
        request.app.state.audit.write(
            AuditEntry(
                event="xianyu.login",
                actor="desktop",
                target="xianyu",
                summary="闲鱼登录验证",
                result="ok" if outcome.ok else "error",
            )
        )
        reconnected = False
        if outcome.ok and resolved.xianyu_backend == "pyxianyu":
            channel_now = request.app.state.channel
            try:
                await _disconnect(request)
                await channel_now.connect()
                await _adapter_manager(request).start_adapter("xianyu_default")
                if request.app.state.xianyu_sync:
                    request.app.state.xianyu_sync.start()
                reconnected = bool(getattr(channel_now, "connected", False))
            except Exception as exc:  # 重连失败不影响"已保存"，前端提示重启
                logger.warning("登录后重连闲鱼通道失败：%s", type(exc).__name__)
        return XianyuLoginResponse(
            ok=outcome.ok,
            unb_masked=outcome.unb_masked,
            message=outcome.message,
            channel_reconnected=reconnected,
            saved_at=outcome.saved_at,
            expires_at=outcome.expires_at,
        )

    @app.post("/api/xianyu/logout")
    async def xianyu_logout(request: Request) -> XianyuLogoutResponse:
        async with request.app.state.login_lock:
            return await _logout(request)

    async def _logout(request: Request) -> XianyuLogoutResponse:
        """删除系统钥匙串中的闲鱼 Cookie（桌面端页面 1「主动登出」）.

        只删除本机保存的登录态；不触达闲鱼服务端。真实通道会断开连接，
        需要重新登录后才能再次连接。
        """
        try:
            store = _secret_store(request)
        except CredentialStoreError as exc:
            raise HTTPException(status_code=503, detail=f"无法访问系统钥匙串：{exc}") from exc
        disconnected = resolved.xianyu_backend == "pyxianyu"
        if disconnected:
            await _disconnect(request)
        try:
            logout_cookie(store)
        except CredentialStoreError as exc:
            raise HTTPException(status_code=503, detail=f"删除钥匙串凭据失败：{exc}") from exc
        audit = cast(AuditSink, request.app.state.audit)
        audit.write(
            AuditEntry(
                event="xianyu.logout",
                actor="desktop",
                target="xianyu",
                summary="已删除本机保存的闲鱼 Cookie",
                result="ok",
            )
        )
        return XianyuLogoutResponse(
            ok=True, message="已登出并删除本机保存的 Cookie", disconnected=disconnected
        )

    @app.get("/api/xianyu/status")
    async def xianyu_status(request: Request) -> ChannelStatus:
        channel_now = request.app.state.channel
        try:
            auth = read_auth_status(
                _secret_store(request), ttl_hours=resolved.xianyu_cookie_ttl_hours
            )
        except CredentialStoreError as exc:
            auth = AuthStatus(False, None, f"无法访问系统钥匙串：{exc}")
        sync: XianyuSync | None = request.app.state.xianyu_sync
        return ChannelStatus(
            sync=sync.progress if sync else {},
            backend=resolved.xianyu_backend,
            connected=bool(getattr(channel_now, "connected", False)),
            last_error=getattr(channel_now, "last_error", None),
            cookie_configured=auth.cookie_configured,
            unb_masked=auth.unb_masked,
            auth_detail=auth.detail,
            saved_at=auth.saved_at,
            expires_at=auth.expires_at,
        )

    @app.post("/api/simulate/inbound")
    async def simulate_inbound(request: Request, payload: InboundRequest) -> SimulateResponse:
        """本地联调用：只有假通道才允许注入消息，真实通道必须由 WebSocket 驱动。"""
        if not isinstance(request.app.state.channel, MockXianyuChannel):
            raise HTTPException(status_code=409, detail="当前通道不是 mock，禁止注入消息")
        inbound = InboundMessage(
            msg_id=payload.msg_id,
            buyer_id=payload.buyer_id,
            buyer_nick=payload.buyer_nick,
            text=payload.text,
            item_id=payload.item_id,
            image_urls=payload.image_urls,
        )
        outcome = await _agent(request).handle(inbound)
        return SimulateResponse(status=outcome.status, reply=outcome.reply, reason=outcome.reason)

    @app.post("/api/simulate/push")
    async def simulate_push(request: Request, payload: InboundRequest) -> dict[str, str]:
        """把消息塞进通道队列，由后台 worker 走完整链路（异步，不返回处理结果）。"""
        channel_now = request.app.state.channel
        if not isinstance(channel_now, MockXianyuChannel):
            raise HTTPException(status_code=409, detail="当前通道不是 mock，禁止注入消息")
        channel_now.push_inbound(
            InboundMessage(
                msg_id=payload.msg_id,
                buyer_id=payload.buyer_id,
                buyer_nick=payload.buyer_nick,
                text=payload.text,
                item_id=payload.item_id,
                image_urls=payload.image_urls,
            )
        )
        return {"status": "accepted"}

    @app.get("/api/sessions")
    async def list_sessions(
        request: Request,
        state: Literal["auto", "paused", "closed"] | None = None,
        q: str | None = None,
        limit: int = 50,
    ) -> SessionsResponse:
        """会话列表（桌面端「会话监控」页）：按最近更新时间倒序，可按状态与关键词过滤.

        `count` 为过滤后的总数；`sessions` 最多返回 `limit` 条（上限 200）。
        列表只读，不会像 `GET /api/sessions/{buyer_id}` 那样为未知买家创建会话。
        """
        sessions = await _machine(request).list_sessions()
        if state is not None:
            sessions = [item for item in sessions if item.state.value == state]
        keyword = (q or "").strip().lower()
        if keyword:
            sessions = [
                item
                for item in sessions
                if keyword in item.buyer_id.lower()
                or keyword in item.buyer_nick.lower()
                or any(keyword in iid.lower() for iid in item.item_ids)
                or any(keyword in m.text.lower() for m in item.messages)
            ]
        sessions.sort(key=lambda item: item.updated_at, reverse=True)
        capped = sessions[: max(1, min(limit, 200))]
        return SessionsResponse(count=len(sessions), sessions=[_list_item(item) for item in capped])

    @app.get("/api/sessions/{buyer_id}")
    async def get_session(request: Request, buyer_id: str) -> SessionView:
        return _view(await _machine(request).get(buyer_id))

    @app.post("/api/sessions/{buyer_id}/pause")
    async def pause_session(request: Request, buyer_id: str, payload: PauseRequest) -> SessionView:
        try:
            machine = _machine(request)
            # 与发送/发图/接管共用同一把买家锁：暂停返回后，不会再有在途自动回复发出。
            async with machine.buyer_lock(buyer_id):
                session = await machine.pause(
                    buyer_id, reason=payload.reason, actor=payload.actor
                )
        except SessionTransitionError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return _view(session)

    @app.post("/api/sessions/{buyer_id}/resume")
    async def resume_session(
        request: Request, buyer_id: str, payload: ResumeRequest
    ) -> ResumeResponse:
        try:
            machine = _machine(request)
            async with machine.buyer_lock(buyer_id):
                session, history = await machine.resume(buyer_id, actor=payload.actor)
        except SessionTransitionError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        view = _view(session)
        return ResumeResponse(
            buyer_id=view.buyer_id,
            buyer_nick=view.buyer_nick,
            item_ids=view.item_ids,
            state=view.state,
            pause_reason=view.pause_reason,
            messages=view.messages,
            rich_messages=view.rich_messages,
            history=[f"{m.role.value}:{m.text}" for m in history],
        )

    @app.get("/api/audit")
    async def read_audit(
        request: Request,
        limit: int = 100,
        event: str | None = None,
        buyer_id: str | None = None,
    ) -> AuditResponse:
        """审计查询（桌面端告警/审计页）：按时间倒序，支持按事件名与买家精确过滤.

        - `event` 精确匹配（如 `session.pause`、`reply.sent`、`qq.send.failed`）；
        - `buyer_id` 匹配条目的 `target` 或 `actor`（会话事件 target、消息事件两者一致）；
        - `count` 为过滤后的总条数，`entries` 最多返回 `limit` 条（上限 500）。
        """
        entries = _audit_entries(request)
        if event:
            entries = [item for item in entries if item.event == event]
        if buyer_id:
            entries = [
                item for item in entries if item.target == buyer_id or item.actor == buyer_id
            ]
        newest_first = list(reversed(entries))
        capped = newest_first[: max(1, min(limit, AUDIT_MAX_LIMIT))]
        return AuditResponse(
            count=len(entries),
            entries=[
                AuditEntryView(
                    ts=item.ts,
                    event=item.event,
                    actor=item.actor,
                    target=item.target,
                    msg_id=item.msg_id,
                    summary=item.summary,
                    result=item.result,
                    extra=dict(item.extra),
                )
                for item in capped
            ],
        )

    # ------------------------------------------------------- 学习 / 每日总结
    @app.get("/api/monitor/dashboard")
    async def monitor_dashboard(request: Request) -> DashboardResponse:
        """鱼小铺看板只读抓取（P3，@experimental）：独立进程运行，失败不影响主链路.

        未配置 `DASHBOARD_URL` 或 `DASHBOARD_ENABLED=false` 时返回 ok=False 与可读原因；
        返回的数值全部为「抓取值」，不声称来自闲鱼官方 API，也不驱动任何自动决策。
        """
        if not resolved.dashboard_enabled:
            return DashboardResponse(
                ok=False, note="看板抓取未启用（DASHBOARD_ENABLED=false）", error="未启用"
            )
        if not resolved.dashboard_url.strip():
            return DashboardResponse(
                ok=False, note="未配置看板地址（DASHBOARD_URL）", error="未配置看板地址"
            )
        cookie_header = ""
        try:
            raw_cookie = _secret_store(request).get(XIANYU_COOKIE_SECRET)
            cookie_header = raw_cookie or ""
        except CredentialStoreError:
            cookie_header = ""
        snapshot: DashboardSnapshot = await scrape_dashboard(
            resolved.dashboard_url,
            cookie_header=cookie_header,
            timeout_seconds=resolved.dashboard_timeout_seconds,
            headless=resolved.dashboard_headless,
        )
        return DashboardResponse(
            ok=snapshot.ok,
            source=snapshot.source,
            url=snapshot.url,
            title=snapshot.title,
            fetched_at=snapshot.fetched_at,
            metrics=[
                DashboardMetricView(label=item.label, value=item.value) for item in snapshot.metrics
            ],
            text_excerpt=snapshot.text_excerpt,
            note=snapshot.note,
            error=snapshot.error,
        )

    @app.get("/api/learning/profiles")
    async def list_profiles(request: Request, q: str | None = None) -> ProfilesResponse:
        """客户档案列表；`deletable` 表示已确认收货满 7 天（删除由前端人工触发）。"""
        store = _learning_store(request)
        now = datetime.now()
        profiles = sorted(
            store.load_profiles().values(), key=lambda item: item.last_seen, reverse=True
        )
        keyword = (q or "").strip().lower()
        if keyword:
            profiles = [
                item
                for item in profiles
                if keyword in item.buyer_id.lower()
                or keyword in item.nick.lower()
                or any(keyword in iid.lower() for iid in item.item_ids)
                or any(keyword in kp.lower() for kp in item.key_points)
                or any(
                    keyword in o.summary.lower() or keyword in (o.item_id or "").lower()
                    for o in item.orders
                )
            ]
        return ProfilesResponse(
            count=len(profiles), profiles=[_profile_view(item, now) for item in profiles]
        )

    @app.get("/api/learning/profiles/{buyer_id}/record")
    async def get_buyer_record(request: Request, buyer_id: str) -> BuyerRecordView:
        """读取单个买家的完整看板记录：档案、关联商品、订单/定制、全部图片与聊天记录."""
        store = _learning_store(request)
        profiles = store.load_profiles()
        profile = profiles.get(buyer_id)
        sessions = await _machine(request).list_sessions()
        session = next((item for item in sessions if item.buyer_id == buyer_id), None)
        if profile is None and session is None:
            raise HTTPException(status_code=404, detail="没有该客户的记录")

        now = datetime.now()
        if profile is None and session is not None:
            from learning.models import BuyerProfile

            profile = BuyerProfile(
                buyer_id=session.buyer_id,
                nick=session.buyer_nick,
                last_seen=session.updated_at,
                item_ids=tuple(session.item_ids),
            )
        assert profile is not None

        chat_entries = store.read_chat(buyer_id, limit=200)
        messages = [
            ChatMessageView(
                role=entry.role,
                text=entry.text,
                ts=entry.ts,
                msg_id=entry.msg_id,
                item_id=entry.item_id,
                image_urls=list(entry.image_urls),
            )
            for entry in chat_entries
        ]
        if session is not None and session.messages:
            seen_keys = {(m.msg_id or "", m.role, m.text) for m in messages}
            for msg in session.messages:
                key = (msg.msg_id or "", msg.role.value, msg.text)
                if key in seen_keys:
                    continue
                seen_keys.add(key)
                messages.append(
                    ChatMessageView(
                        role=msg.role.value,
                        text=msg.text,
                        ts=msg.ts,
                        msg_id=msg.msg_id,
                        item_id=msg.item_id,
                        image_urls=list(msg.image_urls),
                    )
                )

        all_item_ids: list[str] = []
        for iid in [*profile.item_ids, *(session.item_ids if session is not None else [])]:
            if iid and iid not in all_item_ids:
                all_item_ids.append(iid)

        kb = _items_kb(request)
        items_out: list[BuyerItemSummaryView] = []
        for iid in all_item_ids:
            kb_rec = kb.get_item(iid)
            if kb_rec is None:
                items_out.append(BuyerItemSummaryView(item_id=iid))
            else:
                first_img: str | None = None
                if kb_rec.images:
                    first_img = (
                        kb_rec.images[0].public_url
                        or f"/api/items/{iid}/images/{kb_rec.images[0].image_id}"
                    )
                elif kb_rec.source_image_urls:
                    first_img = kb_rec.source_image_urls[0]
                items_out.append(
                    BuyerItemSummaryView(
                        item_id=iid,
                        title=kb_rec.title,
                        price=kb_rec.price,
                        has_notes=bool(kb_rec.notes.strip()),
                        image_url=first_img,
                    )
                )

        return BuyerRecordView(
            profile=_profile_view(profile, now),
            session_state=session.state.value if session is not None else None,
            items=items_out,
            orders=[
                BuyerOrderView(
                    order_id=order.order_id,
                    ts=order.ts,
                    kind=order.kind,
                    item_id=order.item_id,
                    summary=order.summary,
                    status=order.status,
                    image_urls=list(order.image_urls),
                )
                for order in reversed(profile.orders)
            ],
            images=[
                BuyerImageView(
                    media_id=img.media_id,
                    ts=img.ts,
                    role=img.role,
                    url=img.url,
                    item_id=img.item_id,
                    caption=img.caption,
                )
                for img in reversed(profile.images)
            ],
            messages=messages,
        )

    @app.post("/api/learning/profiles/{buyer_id}/received")
    async def mark_profile_received(request: Request, buyer_id: str) -> ProfileView:
        """人工标记「已确认收货」，用于前端展示 N 天倒计时与可删除提示。"""
        store = _learning_store(request)
        updated = store.mark_received(buyer_id)
        if updated is None:
            raise HTTPException(status_code=404, detail="没有该客户的档案")
        return _profile_view(updated, datetime.now())

    @app.delete("/api/learning/profiles/{buyer_id}")
    async def delete_profile(request: Request, buyer_id: str) -> DeleteProfileResponse:
        """删除客户档案（前端人工选择）；总结与话术不受影响。"""
        store = _learning_store(request)
        deleted = store.delete_profile(buyer_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="没有该客户的档案")
        return DeleteProfileResponse(buyer_id=buyer_id, deleted=True)

    @app.get("/api/learning/summaries")
    async def list_summaries(request: Request, limit: int = 20) -> SummariesResponse:
        store = _learning_store(request)
        items = store.list_summaries(limit=min(max(limit, 1), 100))
        return SummariesResponse(
            summaries=[SummaryFileView(date=day, content=text) for day, text in items]
        )

    @app.post("/api/learning/summarize")
    async def summarize_now(request: Request, day: str | None = None) -> SummaryView:
        """立刻跑一次每日总结（运维/联调用），会写文件并更新话术库。"""
        _learning_store(request)  # 未启用时直接 503
        if day is not None:
            try:
                _learning_store(request)._validated_day(day)
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
        summarizer = getattr(request.app.state, "summarizer", None)
        if not isinstance(summarizer, DailySummarizer):
            raise HTTPException(status_code=503, detail="学习模块未启用")
        summary = await summarizer.run(day)
        return SummaryView(
            date=summary.date,
            summary=summary.summary,
            counts=summary.counts,
            profile_count=summary.profile_count,
            playbook_added=summary.playbook_added,
        )

    @app.get("/api/learning/playbook")
    async def list_playbook(request: Request) -> PlaybookResponse:
        playbook = getattr(request.app.state, "playbook", None)
        if not isinstance(playbook, Playbook):
            raise HTTPException(status_code=503, detail="学习模块未启用")
        entries = playbook.entries()
        return PlaybookResponse(
            count=len(entries),
            entries=[
                PlaybookEntryView(
                    entry_id=item.entry_id,
                    trigger=item.trigger,
                    reply=item.reply,
                    source=item.source,
                    created_at=item.created_at,
                    hits=item.hits,
                )
                for item in entries
            ],
        )

    # ------------------------------------------------- AstrBot 控制面契约（阶段 2）
    def _adapter_manager(request: Request) -> AdapterManager:
        mgr = getattr(request.app.state, "adapter_manager", None)
        if not isinstance(mgr, AdapterManager):
            raise HTTPException(status_code=503, detail="AdapterManager 未初始化")
        return mgr

    def _trace_store(request: Request) -> TraceStore:
        store = getattr(request.app.state, "trace_store", None)
        if store is None:
            raise HTTPException(status_code=503, detail="TraceStore 未初始化")
        return cast(TraceStore, store)

    @app.get("/api/adapters/schemas")
    async def list_adapter_schemas(request: Request) -> AdapterSchemasResponse:
        mgr = _adapter_manager(request)
        return AdapterSchemasResponse(schemas=mgr.config_schemas())

    @app.get("/api/adapters")
    async def list_adapters(request: Request) -> AdaptersListResponse:
        mgr = _adapter_manager(request)
        report = mgr.health_report()
        return AdaptersListResponse(
            count=len(report),
            adapters=[AdapterHealthView(**item.to_dict()) for item in report],
        )

    @app.post("/api/adapters/{instance_id}/toggle")
    async def toggle_adapter(
        instance_id: str,
        body: AdapterToggleRequest,
        request: Request,
    ) -> AdapterHealthView:
        mgr = _adapter_manager(request)
        try:
            if body.enabled:
                await mgr.start_adapter(instance_id)
            else:
                await mgr.stop_adapter(instance_id)
        except AdapterNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except AdapterNotConfiguredError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        adapter = mgr.get(instance_id)
        assert adapter is not None
        return AdapterHealthView(**adapter.health().to_dict())

    @app.get("/api/sessions/{umo}/traces")
    async def get_session_traces(
        umo: str,
        request: Request,
        limit: int = 50,
    ) -> TracesResponse:
        store = _trace_store(request)
        clamped = max(1, min(limit, 200))
        items = store.list_by_umo(umo, limit=clamped)
        return TracesResponse(
            umo=umo,
            count=len(items),
            traces=[item.to_dict() for item in items],
        )

    @app.get("/api/agent/traces")
    async def list_agent_traces(
        request: Request,
        limit: int = 50,
        umo: str = "",
    ) -> TracesResponse:
        """全局最近 Trace 查询；umo 非空时仅返回该会话轨迹。"""
        store = _trace_store(request)
        clamped = max(1, min(limit, 200))
        target = umo.strip()
        items = (
            store.list_by_umo(target, limit=clamped)
            if target
            else store.list_recent(limit=clamped)
        )
        return TracesResponse(
            umo=target,
            count=len(items),
            traces=[item.to_dict() for item in items],
        )

    @app.get("/api/mcp/tools")
    async def list_mcp_tools(request: Request) -> McpToolsResponse:
        registry = cast(
            McpToolRegistry | None, getattr(request.app.state, "mcp_registry", None)
        )
        if registry is None:
            return McpToolsResponse(server_count=0, tool_count=0, servers=[])
        statuses = registry.status()
        servers = [
            McpServerStatusView(
                name=str(item["name"]),
                transport=str(item["transport"]),
                connected=bool(item["connected"]),
                tool_count=int(item["tool_count"]),
                tools=[McpToolView(**t) for t in item["tools"]],
                last_error=item["last_error"],
            )
            for item in statuses
        ]
        return McpToolsResponse(
            server_count=len(servers),
            tool_count=sum(s.tool_count for s in servers),
            servers=servers,
        )

    @app.get("/api/personas")
    async def list_personas(request: Request) -> PersonasResponse:
        registry = cast(
            PersonaRegistry | None, getattr(request.app.state, "persona_registry", None)
        )
        if registry is None:
            return PersonasResponse(count=0, personas=[])
        items = registry.list_personas()
        return PersonasResponse(
            count=len(items),
            personas=[PersonaView(**item) for item in items],
        )

    @app.get("/api/plugins")
    async def list_plugins(request: Request) -> PluginsResponse:
        registry = cast(
            PluginRegistry | None, getattr(request.app.state, "plugin_registry", None)
        )
        if registry is None:
            return PluginsResponse(count=0, plugins=[])
        items = registry.list_plugins()
        return PluginsResponse(
            count=len(items),
            plugins=[PluginView(**item) for item in items],
        )

    @app.post("/api/plugins/{plugin_id}/toggle")
    async def toggle_plugin(
        plugin_id: str,
        body: PluginToggleRequest,
        request: Request,
    ) -> PluginView:
        registry = cast(
            PluginRegistry | None, getattr(request.app.state, "plugin_registry", None)
        )
        if registry is None:
            raise HTTPException(status_code=503, detail="PluginRegistry 未初始化")
        try:
            data = (
                registry.enable(plugin_id)
                if body.enabled
                else registry.disable(plugin_id)
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return PluginView(**data)

    @app.get("/api/scheduler/jobs")
    async def list_scheduler_jobs(request: Request) -> SchedulerJobsResponse:
        sched = cast(
            UmoScheduler | None, getattr(request.app.state, "scheduler", None)
        )
        if sched is None:
            return SchedulerJobsResponse(count=0, jobs=[])
        items = sched.list_jobs()
        return SchedulerJobsResponse(
            count=len(items),
            jobs=[ScheduledJobView(**item) for item in items],
        )

    @app.post("/api/scheduler/jobs/{job_id}/toggle")
    async def toggle_scheduler_job(
        job_id: str,
        body: JobToggleRequest,
        request: Request,
    ) -> ScheduledJobView:
        sched = cast(
            UmoScheduler | None, getattr(request.app.state, "scheduler", None)
        )
        if sched is None:
            raise HTTPException(status_code=503, detail="UmoScheduler 未初始化")
        try:
            data = sched.toggle(job_id, body.enabled)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return ScheduledJobView(**data)

    return app


app = create_app()
