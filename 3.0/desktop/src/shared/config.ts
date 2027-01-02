/**
 * 桌面端配置与密钥契约（AGENTS.md §11.6 / §12，与 service/config.py 全量对齐）。
 * - 非敏感项存 userData/config.json；
 * - 敏感项（LLM API Key、QQ Bot Secret、管理密码哈希）经 safeStorage 加密落盘；
 * - 渲染进程永远拿不到密钥明文，只看到 `llmApiKeyConfigured` / `qqBotSecretConfigured`。
 */

export type XianyuBackendOption = 'mock' | 'pyxianyu';
export type SessionBackendOption = 'memory' | 'sqlite' | 'redis';
export type WecomNotifyTransportOption = 'auto' | 'webhook' | 'bot';

export interface AppConfig {
  // ---- LLM 配置 ----
  llmBaseUrl: string;
  llmModel: string;
  llmTimeoutSeconds: number;
  llmExtraBody: string;
  llmProvidersJson: string;
  llmProvider: string;

  // ---- QQ Bot 配置（无独立 Token，AppSecret 同时用于取 access_token 与回调签名） ----
  qqBotAppId: string;
  qqTargetGroupOpenid: string;
  qqAdminUserIds: string;
  qqAllowAllGroupMembers: boolean;
  qqApiBase: string;
  qqTokenUrl: string;
  qqWsEnabled: boolean;
  qqWsUrl: string;
  qqWsIntents: number;
  qqMaxSendAttempts: number;
  qqSendTimeoutSeconds: number;
  qqNotifyTextLimit: number;
  qqNlEnabled: boolean;
  qqNlConfirmTtlSeconds: number;
  qqChatEnabled: boolean;
  qqChatContextEnabled: boolean;
  qqChatMaxChars: number;
  qqChatMinIntervalSeconds: number;
  qqChatGroupPerMinute: number;

  // ---- 企业微信 Bot 配置（长连接 / webhook / URL 回调） ----
  wecomBotId: string;
  wecomTargetChatId: string;
  wecomAdminUserIds: string;
  wecomAllowAllGroupMembers: boolean;
  wecomWsEnabled: boolean;
  wecomWsUrl: string;
  wecomWsHeartbeatSeconds: number;
  wecomNotifyTransport: WecomNotifyTransportOption;
  wecomMaxSendAttempts: number;
  wecomSendTimeoutSeconds: number;
  wecomNotifyTextLimit: number;
  wecomCallbackReceiveId: string;
  wecomNlEnabled: boolean;
  wecomNlConfirmTtlSeconds: number;
  wecomChatEnabled: boolean;
  wecomChatContextEnabled: boolean;
  wecomChatMaxChars: number;
  wecomChatMinIntervalSeconds: number;
  wecomChatGroupPerMinute: number;

  // ---- 个人微信（本机 4.x 客户端） ----
  wechatNotifyTextLimit: number;
  wechatAllowAllMembers: boolean;
  /** 个人微信群里的自然语言指令（@机器人 说人话，由 LLM 识别意图） */
  wechatNlEnabled: boolean;
  /** 自然语言提议的确认有效期（秒） */
  wechatNlConfirmTtlSeconds: number;

  // ---- 通用 / 拟人化 / 学习 / 路径配置 ----
  xianyuBackend: XianyuBackendOption;
  sessionBackend: SessionBackendOption;
  redisUrl: string;
  sessionHistoryLimit: number;
  dailySummaryAt: string;
  learningEnabled: boolean;
  playbookMaxEntries: number;
  playbookInjectChars: number;
  maxReplyChars: number;
  /** 自动回复频率上限（条/分钟）；0 = 不限制 */
  autoReplyRateLimitPerMinute: number;
  /** 受控 Tool-Calling Agent（默认关闭，保持既有单轮链路） */
  agentToolCallingEnabled: boolean;
  agentToolMaxSteps: number;
  mcpServersJson: string;
  agentPersonasJson: string;
  embeddingBaseUrl: string;
  embeddingModel: string;
  /** 跨渠道回复汇报聚合窗口（秒）；0 = 逐条汇报 */
  replyReportWindowSeconds: number;
  humanlikeTypingEnabled: boolean;
  humanlikeMsPerChar: number;
  humanlikeMinDelayMs: number;
  humanlikeMaxDelayMs: number;
  humanlikeSplitReplyEnabled: boolean;
  visionUnderstandingEnabled: boolean;
  /** 可选自定义路径：留空则使用默认路径（打包态默认落在 userData） */
  replyRulesPath: string;
  auditLogPath: string;
  learningDataDir: string;
  /** 闲鱼登录态预计有效期（小时，仅用于界面估算提示） */
  xianyuCookieTtlHours: number;
  /** P3 看板抓取（@experimental，只读，独立进程） */
  dashboardEnabled: boolean;
  dashboardUrl: string;
  dashboardTimeoutSeconds: number;
  dashboardHeadless: boolean;
}

export const DEFAULT_APP_CONFIG: AppConfig = {
  llmBaseUrl: 'https://api.deepseek.com/v1',
  llmModel: 'deepseek-flash',
  llmTimeoutSeconds: 30,
  llmExtraBody: '{"thinking": {"type": "disabled"}}',
  llmProvidersJson: '',
  llmProvider: '',

  qqBotAppId: '',
  qqTargetGroupOpenid: '',
  qqAdminUserIds: '',
  qqAllowAllGroupMembers: false,
  qqApiBase: 'https://api.sgroup.qq.com',
  qqTokenUrl: 'https://bots.qq.com/app/getAppAccessToken',
  qqWsEnabled: false,
  qqWsUrl: 'wss://api.sgroup.qq.com/websocket',
  qqWsIntents: 1 << 25,
  qqMaxSendAttempts: 3,
  qqSendTimeoutSeconds: 10,
  qqNotifyTextLimit: 800,
  qqNlEnabled: true,
  qqNlConfirmTtlSeconds: 120,
  qqChatEnabled: false,
  qqChatContextEnabled: false,
  qqChatMaxChars: 300,
  qqChatMinIntervalSeconds: 5,
  qqChatGroupPerMinute: 20,

  wecomBotId: '',
  wecomTargetChatId: '',
  wecomAdminUserIds: '',
  wecomAllowAllGroupMembers: false,
  wecomWsEnabled: true,
  wecomWsUrl: 'wss://openws.work.weixin.qq.com',
  wecomWsHeartbeatSeconds: 30,
  wecomNotifyTransport: 'auto',
  wecomMaxSendAttempts: 3,
  wecomSendTimeoutSeconds: 10,
  wecomNotifyTextLimit: 4000,
  wecomCallbackReceiveId: '',
  wecomNlEnabled: true,
  wecomNlConfirmTtlSeconds: 120,
  wecomChatEnabled: false,
  wecomChatContextEnabled: false,
  wecomChatMaxChars: 300,
  wecomChatMinIntervalSeconds: 5,
  wecomChatGroupPerMinute: 20,

  wechatNotifyTextLimit: 2000,
  wechatAllowAllMembers: false,
  wechatNlEnabled: true,
  wechatNlConfirmTtlSeconds: 120,

  xianyuBackend: 'mock',
  sessionBackend: 'sqlite',
  redisUrl: 'redis://127.0.0.1:6379/0',
  sessionHistoryLimit: 10,
  dailySummaryAt: '23:30',
  learningEnabled: true,
  playbookMaxEntries: 60,
  playbookInjectChars: 700,
  maxReplyChars: 200,
  autoReplyRateLimitPerMinute: 0,
  agentToolCallingEnabled: false,
  agentToolMaxSteps: 4,
  mcpServersJson: '',
  agentPersonasJson: '',
  embeddingBaseUrl: '',
  embeddingModel: '',
  replyReportWindowSeconds: 60,
  humanlikeTypingEnabled: true,
  humanlikeMsPerChar: 40,
  humanlikeMinDelayMs: 400,
  humanlikeMaxDelayMs: 4000,
  humanlikeSplitReplyEnabled: false,
  visionUnderstandingEnabled: false,
  replyRulesPath: '',
  auditLogPath: '',
  learningDataDir: '',
  xianyuCookieTtlHours: 24,
  dashboardEnabled: false,
  dashboardUrl: '',
  dashboardTimeoutSeconds: 45,
  dashboardHeadless: true,
};

export interface SecretStatus {
  llmApiKeyConfigured: boolean;
  qqBotSecretConfigured: boolean;
  wecomBotSecretConfigured: boolean;
  wecomWebhookUrlConfigured: boolean;
  wecomCallbackTokenConfigured: boolean;
  wecomCallbackEncodingAesKeyConfigured: boolean;
  /** 个人微信通知目标与会话白名单；含联系人标识，仅加密保存。 */
  wechatNotifyTargetsConfigured: boolean;
  /** 个人微信指令管理员 sender ID 列表；含个人信息，仅加密保存。 */
  wechatAdminUserIdsConfigured: boolean;
  /** 按供应商声明的 api_key_env 返回是否已配置，不返回任何密钥值。 */
  llmProviderKeysConfigured?: Record<string, boolean>;
  embeddingApiKeyConfigured: boolean;
  /** 按 MCP Server 声明的 auth_header_env 返回是否已配置，不返回任何密钥值。 */
  mcpAuthHeadersConfigured?: Record<string, boolean>;
}

/** 渲染进程读取配置时拿到的快照（不含任何密钥明文） */
export interface ConfigSnapshot {
  config: AppConfig;
  secrets: SecretStatus;
}

/** 保存配置时的请求体；密钥字段留空表示不修改 */
export interface ConfigSavePayload {
  config: Partial<AppConfig>;
  secrets?: {
    llmApiKey?: string;
    qqBotSecret?: string;
    wecomBotSecret?: string;
    wecomWebhookUrl?: string;
    wecomCallbackToken?: string;
    wecomCallbackEncodingAesKey?: string;
    wechatNotifyTargets?: string;
    wechatAdminUserIds?: string;
    /** 键为供应商 JSON 中的 api_key_env，值只用于加密存储。 */
    llmProviderKeys?: Record<string, string>;
    embeddingApiKey?: string;
    /** 键为 MCP Server 声明的 auth_header_env，值仅用于加密存储。 */
    mcpAuthHeaders?: Record<string, string>;
  };
}

export interface AuthStatus {
  hasPassword: boolean;
  /** 是否已经设置找回密码的问题与答案 */
  hasRecovery: boolean;
  /** 找回问题本身可以展示；答案只保存哈希，永不回显 */
  recoveryQuestion: string | null;
  /** 锁定截止时间戳（ms）；未锁定时为 null */
  lockedUntil: number | null;
  retryAfterSeconds: number;
  /** 当前这一轮还剩多少次尝试机会 */
  attemptsRemaining: number;
  /** 已触发锁定的次数（0 表示尚未锁定；超过 3 后沿用 15 分钟） */
  lockoutStage: number;
  /** 本机是否已记住登录（受信任设备） */
  trustedDevice: boolean;
}

export interface AuthSession {
  token: string;
  /** null 表示本次应用会话内持续有效，不因打开设置页或失焦而重复验证 */
  expiresAt: number | null;
}

export interface TestQqRequest {
  appId?: string;
  secret?: string;
  tokenUrl?: string;
}

export interface TestQqResult {
  connected: boolean;
  message: string;
}

/** 主进程代为请求供应商 /models 的输入；apiKey 仅用于本次请求，不落盘 */
export interface FetchProviderModelsRequest {
  baseUrl: string;
  apiKeyEnv?: string;
  apiKey?: string;
}

/** 自动获取供应商模型列表的结果；错误信息不含 API Key */
export interface ProviderModelsResult {
  ok: boolean;
  models: string[];
  message?: string;
}
