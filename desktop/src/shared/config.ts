/**
 * 桌面端配置与密钥契约（AGENTS.md §11.6 / §12）。
 * - 非敏感项存 userData/config.json；
 * - 敏感项（LLM API Key、QQ Bot Secret、管理密码哈希）经 safeStorage 加密落盘；
 * - 渲染进程永远拿不到密钥明文，只看到 `llmApiKeyConfigured` / `qqBotSecretConfigured`。
 */

export type XianyuBackendOption = 'mock' | 'pyxianyu';
export type SessionBackendOption = 'memory' | 'redis';

export interface AppConfig {
  // LLM 配置
  llmBaseUrl: string;
  llmModel: string;
  // QQ Bot 配置（无独立 Token，AppSecret 同时用于取 access_token 与回调签名）
  qqBotAppId: string;
  qqTargetGroupOpenid: string;
  qqAdminUserIds: string;
  qqTokenUrl: string;
  qqWsEnabled: boolean;
  qqNlEnabled: boolean;
  qqChatEnabled: boolean;
  qqChatContextEnabled: boolean;
  // 通用配置
  xianyuBackend: XianyuBackendOption;
  sessionBackend: SessionBackendOption;
  redisUrl: string;
  dailySummaryAt: string;
  learningEnabled: boolean;
  maxReplyChars: number;
}

export const DEFAULT_APP_CONFIG: AppConfig = {
  llmBaseUrl: '',
  llmModel: 'deepseek-flash',
  qqBotAppId: '',
  qqTargetGroupOpenid: '',
  qqAdminUserIds: '',
  qqTokenUrl: 'https://bots.qq.com/app/getAppAccessToken',
  qqWsEnabled: false,
  qqNlEnabled: false,
  qqChatEnabled: false,
  qqChatContextEnabled: false,
  xianyuBackend: 'mock',
  sessionBackend: 'memory',
  redisUrl: 'redis://127.0.0.1:6379/0',
  dailySummaryAt: '23:30',
  learningEnabled: false,
  maxReplyChars: 200,
};

export interface SecretStatus {
  llmApiKeyConfigured: boolean;
  qqBotSecretConfigured: boolean;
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
  };
}

export interface AuthStatus {
  hasPassword: boolean;
  /** 锁定截止时间戳（ms）；未锁定时为 null */
  lockedUntil: number | null;
  retryAfterSeconds: number;
}

export interface AuthSession {
  token: string;
  expiresAt: number;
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
