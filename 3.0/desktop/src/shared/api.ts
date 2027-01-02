/**
 * 后端 HTTP 契约（与 service/main.py 的 Pydantic 模型一一对应，以 FastAPI /docs 为准）。
 * 组件内禁止重新声明这些结构（AGENTS.md §5.2）。
 */

/** 会话状态取值由后端决定；前端只展示，不做推断（AGENTS.md §11.4）。 */
export type SessionState = 'auto' | 'paused' | 'closed';

export const SESSION_STATES: readonly SessionState[] = ['auto', 'paused', 'closed'];

/** GET /healthz */
export interface HealthResponse {
  status: string;
  rules_sha256: string;
  session_backend: string;
  xianyu_backend: string;
  llm_active: string;
  qq_configured: boolean;
  wecom_configured?: boolean;
  wechat_configured?: boolean;
  learning_enabled: boolean;
}

export interface ChatMessageView {
  role: string;
  text: string;
  ts: string;
  msg_id: string | null;
  item_id: string | null;
  image_urls: string[];
}

/** GET /api/sessions 的列表项 */
export interface SessionListItem {
  buyer_id: string;
  buyer_nick?: string;
  item_ids?: string[];
  image_count?: number;
  state: SessionState;
  pause_reason: string | null;
  updated_at: string;
  message_count: number;
  last_message: string | null;
}

/** GET /api/sessions?state=&q=&limit= */
export interface SessionsResponse {
  /** 过滤后的总数；sessions 可能被 limit 截断 */
  count: number;
  sessions: SessionListItem[];
}

/** GET /api/sessions/{buyer_id}、POST .../pause */
export interface SessionView {
  buyer_id: string;
  buyer_nick?: string;
  item_ids?: string[];
  state: SessionState;
  pause_reason: string | null;
  messages: string[];
  rich_messages?: ChatMessageView[];
}

/** POST /api/sessions/{buyer_id}/resume */
export interface ResumeResponse extends SessionView {
  history: string[];
}

/** POST .../pause 请求体 */
export interface PauseRequest {
  actor: string;
  reason: string;
}

/** POST .../resume 请求体 */
export interface ResumeRequest {
  actor: string;
}

/** GET /api/audit 的条目 */
export interface AuditEntry {
  ts: string;
  event: string;
  actor: string;
  target: string;
  msg_id: string | null;
  summary: string;
  result: string;
  extra: Record<string, unknown>;
}

/** GET /api/audit?limit=&event=&buyer_id= */
export interface AuditResponse {
  invalid_lines?: number;
  /** 过滤后的总条数；entries 按时间倒序且受 limit 截断 */
  count: number;
  entries: AuditEntry[];
}

export interface RecoveryJob {
  id: string;
  buyer_id: string;
  kind: string;
  part: string;
  state: string;
  attempts: number;
  updated_at: string;
  reason: string;
}

export interface RecoveryResponse {
  count: number;
  jobs: RecoveryJob[];
}

/** 后端对 limit 的上限（超出由后端截断） */
export const SESSIONS_MAX_LIMIT = 200;
export const AUDIT_MAX_LIMIT = 500;

/** GET /api/llm/providers */
export interface ProviderStatusView {
  name: string;
  model: string;
  active: boolean;
  failures: number;
  last_error: string | null;
  roles?: string[];
}

export interface ProvidersResponse {
  active: string;
  providers: ProviderStatusView[];
}

/** POST /api/llm/test */
export interface LlmTestResponse {
  ok: boolean;
  name: string;
  model: string;
  latency_ms: number;
  detail: string;
}

/** POST /api/simulate/inbound（仅 mock 闲鱼通道可用） */
export interface SimulateInboundRequest {
  msg_id: string;
  buyer_id: string;
  buyer_nick?: string;
  text: string;
  item_id?: string;
  image_urls?: string[];
}

export interface SimulateResponse {
  status: string;
  reply: string | null;
  reason: string | null;
}

/** GET /api/qq/status */
export interface QqStatusResponse {
  configured: boolean;
  api_base?: string;
  group_configured?: boolean;
  admin_count: number;
  commands_ready?: boolean;
  ws_enabled: boolean;
  ws_connected: boolean;
  last_ws_event_at: string | null;
  last_ws_error: string | null;
}

/** GET /api/wecom/status */
export interface WecomStatusResponse {
  configured: boolean;
  bot_configured: boolean;
  webhook_configured: boolean;
  callback_configured?: boolean;
  target_chat_configured: boolean;
  admin_count: number;
  commands_ready: boolean;
  ws_enabled: boolean;
  ws_connected: boolean;
  last_ws_event_at: string | null;
  last_ws_error: string | null;
  notify_transport: string;
  transport: string;
}

/** GET /api/wechat/status；不返回 token、二维码或联系人标识 */
export interface WechatStatusResponse {
  configured: boolean;
  notify_target_count: number;
  logged_in: boolean;
  ready: boolean;
  last_error: string | null;
  commands_ready: boolean;
  admin_count: number;
}

/** POST /api/wechat/logout */
/** 商品/会话同步结果 */
export interface SyncResult {
  count: number;
  failed?: number;
}

export interface SyncProgress extends SyncResult {
  state: 'waiting' | 'running' | 'ok' | 'partial' | 'error';
  detail: string;
  finished_at: string | null;
}

/** GET /api/xianyu/status */
export interface ChannelStatus {
  sync?: Partial<Record<'items' | 'conversations', SyncProgress>>;
  last_error?: string | null;
  backend: string;
  connected: boolean;
  cookie_configured: boolean;
  unb_masked: string | null;
  auth_detail: string;
  /** 本地记录的保存时间（ISO8601 UTC） */
  saved_at?: string | null;
  /** 按保存时间估算的预计过期时间（ISO8601 UTC），不是平台权威值 */
  expires_at?: string | null;
}

/** POST /api/xianyu/login */
export interface XianyuLoginResponse {
  ok: boolean;
  unb_masked: string | null;
  message: string;
  channel_reconnected: boolean;
  saved_at?: string | null;
  expires_at?: string | null;
}

/** POST /api/xianyu/logout */
export interface XianyuLogoutResponse {
  ok: boolean;
  message: string;
  disconnected: boolean;
}

/** GET /api/alerts */
export type AlertKind = 'escalation' | 'customization' | 'alert' | 'system';

export interface AlertItem {
  ts: string;
  kind: AlertKind | string;
  event: string;
  buyer_id: string;
  msg_id: string | null;
  summary: string;
  result: string;
  detail: Record<string, string>;
}

export interface AlertsResponse {
  count: number;
  alerts: AlertItem[];
}

export const ALERTS_MAX_LIMIT = 500;

/** GET /api/items/{item_id} */
export interface ItemView {
  item_id: string;
  title: string;
  description: string;
  price: string;
  condition: string;
  attributes: Record<string, string>;
  image_urls: string[];
}

/** POST /api/rules/reload */
export interface RulesReloadResponse {
  sha256: string;
  loaded_at: string;
  path: string;
}

/** GET /api/learning/profiles */
export interface ProfileView {
  buyer_id: string;
  nick: string;
  message_count: number;
  customizations: number;
  human_replies: number;
  key_points: string[];
  last_seen: string;
  received_at: string | null;
  days_since_received: number | null;
  deletable: boolean;
  item_ids?: string[];
  order_count?: number;
  image_count?: number;
}

export interface BuyerItemSummaryView {
  item_id: string;
  title: string;
  price: string;
  has_notes: boolean;
  image_url: string | null;
}

export interface BuyerOrderView {
  order_id: string;
  ts: string;
  kind: string;
  item_id: string | null;
  summary: string;
  status: string;
  image_urls: string[];
}

export interface BuyerImageView {
  media_id: string;
  ts: string;
  role: string;
  url: string;
  item_id: string | null;
  caption: string;
}

export interface BuyerRecordView {
  profile: ProfileView;
  session_state: string | null;
  items: BuyerItemSummaryView[];
  orders: BuyerOrderView[];
  images: BuyerImageView[];
  messages: ChatMessageView[];
}

export interface ProfilesResponse {
  count: number;
  profiles: ProfileView[];
}

export interface DeleteProfileResponse {
  buyer_id: string;
  deleted: boolean;
}

/** GET /api/learning/summaries */
export interface SummaryFileView {
  date: string;
  content: string;
}

export interface SummariesResponse {
  summaries: SummaryFileView[];
}

/** POST /api/learning/summarize */
export interface SummaryView {
  date: string;
  summary: string;
  counts: Record<string, number>;
  profile_count: number;
  playbook_added: number;
}

/** GET /api/learning/playbook */
export interface PlaybookEntryView {
  entry_id: string;
  trigger: string;
  reply: string;
  source: string;
  created_at: string;
  hits: number;
}

export interface PlaybookResponse {
  count: number;
  entries: PlaybookEntryView[];
}

/** GET /api/monitor/questions */
export interface MonitorQuestionView {
  question: string;
  count: number;
  buyer_count: number;
  last_seen: string;
  topics: string[];
}

export interface MonitorTopicView {
  topic: string;
  question_count: number;
  rules_covered: boolean;
  item_covered: boolean | null;
  gap: boolean;
}

export interface MonitorQuestionsResponse {
  days: number;
  scanned_messages: number;
  question_messages: number;
  questions: MonitorQuestionView[];
  topics: MonitorTopicView[];
  gaps: MonitorTopicView[];
  item_id: string | null;
  item_found: boolean | null;
  generated_at: string;
}

/** 商品补充图片（本地资料库） */
export interface ItemImageView {
  image_id: string;
  filename: string;
  mime_type: string;
  send_note: string;
  public_url: string;
  created_at: string;
}

/** GET /api/items 列表项 */
export interface ItemKnowledgeSummary {
  item_id: string;
  title: string;
  price: string;
  has_notes: boolean;
  aliases: string[];
  image_count: number;
  updated_at: string;
}

export interface ItemKnowledgeListResponse {
  count: number;
  items: ItemKnowledgeSummary[];
}

/** GET / PUT /api/items/{item_id}/knowledge */
export interface ItemKnowledgeDetail {
  item_id: string;
  title: string;
  description: string;
  price: string;
  condition: string;
  attributes: Record<string, string>;
  source_image_urls: string[];
  notes: string;
  aliases: string[];
  images: ItemImageView[];
  updated_at: string;
}

export interface SaveItemKnowledgePayload {
  title?: string;
  notes: string;
  aliases: string[];
}

export interface UploadItemImagePayload {
  content_base64: string;
  mime_type: string;
  send_note: string;
  public_url?: string;
}

export interface DeleteItemImageResponse {
  item_id: string;
  image_id: string;
  deleted: boolean;
}

/** GET /api/monitor/dashboard（P3，@experimental，只读抓取值） */
export interface DashboardMetricView {
  label: string;
  value: string;
}

export interface DashboardResponse {
  ok: boolean;
  source: string;
  url: string;
  title: string;
  fetched_at: string;
  metrics: DashboardMetricView[];
  text_excerpt: string;
  note: string;
  error: string | null;
}

/** GET /api/monitor/overview?days=（只读本地聚合，不含闲鱼官方交易/物流数据） */
export interface DailyStatView {
  date: string;
  inbound_messages: number;
  auto_replies: number;
  customizations: number;
  escalations: number;
  rate_limited: number;
  alerts: number;
}

export interface ReasonCountView {
  reason: string;
  count: number;
}

export interface ChannelMetricsView {
  channel: string;
  notify_ok: number;
  notify_failed: number;
  commands: number;
  chat_answers: number;
  nl_confirmed: number;
  conflicts: number;
}

export interface HotItemStatView {
  item_id: string;
  title: string;
  buyer_count: number;
  has_notes: boolean;
  image_count: number;
}

export interface SessionSummaryView {
  total: number;
  auto: number;
  paused: number;
  closed: number;
}

export interface CustomerSummaryView {
  total_profiles: number;
  with_customization: number;
  received: number;
  deletable: number;
  playbook_entries: number;
  total_playbook_hits: number;
}

export interface MonitorOverviewResponse {
  days: number;
  generated_at: string;
  data_note: string;
  sessions: SessionSummaryView;
  customers: CustomerSummaryView;
  today: DailyStatView;
  window_totals: DailyStatView;
  auto_reply_rate: number;
  daily: DailyStatView[];
  escalation_reasons: ReasonCountView[];
  channels: ChannelMetricsView[];
  hot_items: HotItemStatView[];
}

/* ------------------------------------------------- AstrBot 控制面契约（阶段 3） */

export type AdapterFieldType =
  | 'string'
  | 'integer'
  | 'number'
  | 'boolean'
  | 'select'
  | 'string_list';

export interface AdapterFieldSchema {
  key: string;
  label: string;
  field_type: AdapterFieldType;
  default: unknown;
  required: boolean;
  is_secret: boolean;
  description: string;
  options: string[];
}

export interface AdapterHealthView {
  instance_id: string;
  channel: string;
  running: boolean;
  healthy: boolean;
  detail: string;
}

/** GET /api/adapters */
export interface AdaptersListResponse {
  count: number;
  adapters: AdapterHealthView[];
}

/** GET /api/adapters/schemas */
export interface AdapterSchemasResponse {
  schemas: Record<string, AdapterFieldSchema[]>;
}

/** POST /api/adapters/{instance_id}/toggle */
export interface AdapterToggleRequest {
  enabled: boolean;
}

export interface TraceStepView {
  step: number;
  kind: string;
  tool_name: string;
  access: string;
  summary: string;
  ok: boolean;
  duration_ms: number;
}

export interface AgentTraceView {
  ts: string;
  umo: string;
  event_id: string;
  matched_rules: string[];
  steps: TraceStepView[];
  guard_blocked: boolean;
  guard_reasons: string[];
  escalated: boolean;
  escalation_reason: string;
  total_ms: number;
}

/** GET /api/sessions/{umo}/traces 与 GET /api/agent/traces */
export interface TracesResponse {
  umo: string;
  count: number;
  traces: AgentTraceView[];
}

/** GET /api/mcp/tools */
export interface McpToolView {
  name: string;
  raw_name: string;
  access: string;
  description: string;
}

export interface McpServerStatusView {
  name: string;
  transport: string;
  connected: boolean;
  tool_count: number;
  tools: McpToolView[];
  last_error: string | null;
}

export interface McpToolsResponse {
  server_count: number;
  tool_count: number;
  servers: McpServerStatusView[];
}

/** GET /api/personas */
export interface PersonaView {
  persona_id: string;
  name: string;
  umo_prefixes: string[];
  has_appendix: boolean;
}

export interface PersonasResponse {
  count: number;
  personas: PersonaView[];
}

/** GET /api/plugins & POST /api/plugins/{plugin_id}/toggle */
export interface PluginView {
  plugin_id: string;
  name: string;
  version: string;
  description: string;
  enabled: boolean;
}

export interface PluginsResponse {
  count: number;
  plugins: PluginView[];
}

export interface PluginToggleRequest {
  enabled: boolean;
}

/** GET /api/scheduler/jobs & POST /api/scheduler/jobs/{job_id}/toggle */
export interface ScheduledJobView {
  job_id: string;
  name: string;
  umo: string;
  interval_seconds: number;
  enabled: boolean;
  description: string;
  run_count: number;
  last_run_at: string | null;
  last_error: string | null;
}

export interface SchedulerJobsResponse {
  count: number;
  jobs: ScheduledJobView[];
}

export interface JobToggleRequest {
  enabled: boolean;
}
