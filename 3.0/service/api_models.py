"""桌面 HTTP 契约模型；运行时 OpenAPI 由这些模型生成。"""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from pipeline import OutcomeStatus
from xianyu_sync import Kind, SyncProgress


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


class AdapterFieldSchemaView(BaseModel):
    key: str
    label: str
    field_type: str = "string"
    default: Any = None
    required: bool = False
    is_secret: bool = False
    description: str = ""
    options: list[str] = Field(default_factory=list)


class AdapterSchemasResponse(BaseModel):
    schemas: dict[str, list[AdapterFieldSchemaView]] = Field(default_factory=dict)


class AdapterToggleRequest(BaseModel):
    enabled: bool


class TraceStepView(BaseModel):
    step: int
    kind: str
    tool_name: str = ""
    access: str = ""
    summary: str = ""
    ok: bool = True
    duration_ms: int = 0


class AgentTraceView(BaseModel):
    ts: str
    umo: str
    event_id: str = ""
    matched_rules: list[str] = Field(default_factory=list)
    steps: list[TraceStepView] = Field(default_factory=list)
    guard_blocked: bool = False
    guard_reasons: list[str] = Field(default_factory=list)
    escalated: bool = False
    escalation_reason: str = ""
    total_ms: int = 0


class TracesResponse(BaseModel):
    umo: str
    count: int
    traces: list[AgentTraceView] = Field(default_factory=list)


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
    invalid_lines: int = 0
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

