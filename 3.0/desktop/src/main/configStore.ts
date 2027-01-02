import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import {
  DEFAULT_APP_CONFIG,
  type AppConfig,
  type ConfigSavePayload,
  type ConfigSnapshot,
  type SecretStatus,
} from '../shared/config';

/** 对 Electron safeStorage 的最小抽象，方便单测注入（AGENTS.md §11.8） */
export interface SecretCipher {
  isEncryptionAvailable(): boolean;
  encryptString(plainText: string): Buffer;
  decryptString(encrypted: Buffer): string;
}

export class StorageUnavailableError extends Error {
  constructor() {
    super('系统安全存储不可用');
    this.name = 'StorageUnavailableError';
  }
}

/** secrets.bin 存在但无法解密/解析：不能当成“从未设置”继续覆盖。 */
export class StorageCorruptError extends Error {
  constructor() {
    super('本地安全存储已损坏或无法解密');
    this.name = 'StorageCorruptError';
  }
}

export class ConfigValidationError extends Error {
  constructor(message: string) {
    super(message);
    this.name = 'ConfigValidationError';
  }
}

interface EncryptedSecrets {
  llmApiKey?: string;
  qqBotSecret?: string;
  wecomBotSecret?: string;
  wecomWebhookUrl?: string;
  wecomCallbackToken?: string;
  wecomCallbackEncodingAesKey?: string;
  wechatNotifyTargets?: string;
  wechatAdminUserIds?: string;
  adminPasswordHash?: string;
  recoveryQuestion?: string;
  recoveryAnswerHash?: string;
  /** 受信任设备标记：仅保存在本机 safeStorage 密文中，渲染层拿不到凭证 */
  trustedDevice?: boolean;
  authLockout?: {
    failedAttempts: number;
    lockoutCount: number;
    lockedUntil: number | null;
  };
  /** 供应商 JSON 中 api_key_env -> 密钥；只在加密 secrets.bin 中保存。 */
  llmProviderKeys?: Record<string, string>;
  embeddingApiKey?: string;
  /** MCP Server 声明的 auth_header_env -> 鉴权头；只在加密 secrets.bin 中保存。 */
  mcpAuthHeaders?: Record<string, string>;
}

const TIME_PATTERN = /^([01]\d|2[0-3]):[0-5]\d$/;

const STRING_LIMITS = {
  llmBaseUrl: 512,
  llmModel: 128,
  llmExtraBody: 2048,
  llmProvidersJson: 16384,
  llmProvider: 128,
  mcpServersJson: 32768,
  agentPersonasJson: 32768,
  embeddingBaseUrl: 512,
  embeddingModel: 128,
  qqBotAppId: 128,
  qqTargetGroupOpenid: 256,
  qqAdminUserIds: 2048,
  qqApiBase: 512,
  qqTokenUrl: 512,
  qqWsUrl: 512,
  wecomBotId: 128,
  wecomTargetChatId: 256,
  wecomAdminUserIds: 2048,
  wecomWsUrl: 512,
  wecomCallbackReceiveId: 128,
  redisUrl: 512,
  replyRulesPath: 512,
  auditLogPath: 512,
  learningDataDir: 512,
  dashboardUrl: 1024,
} as const;

type StringConfigKey = keyof typeof STRING_LIMITS;

const BOOL_KEYS = [
  'qqAllowAllGroupMembers',
  'qqWsEnabled',
  'qqNlEnabled',
  'qqChatEnabled',
  'qqChatContextEnabled',
  'wecomAllowAllGroupMembers',
  'wecomWsEnabled',
  'wecomNlEnabled',
  'wecomChatEnabled',
  'wecomChatContextEnabled',
  'wechatAllowAllMembers',
  'wechatNlEnabled',
  'learningEnabled',
  'humanlikeTypingEnabled',
  'agentToolCallingEnabled',
  'humanlikeSplitReplyEnabled',
  'visionUnderstandingEnabled',
  'dashboardEnabled',
  'dashboardHeadless',
] as const;

const NUMBER_RULES = {
  llmTimeoutSeconds: { min: 1, max: 300, integer: false },
  qqWsIntents: { min: 0, max: 2_147_483_647, integer: true },
  qqMaxSendAttempts: { min: 1, max: 3, integer: true }, // AGENTS.md §5.7 硬性上限 3
  qqSendTimeoutSeconds: { min: 1, max: 120, integer: false },
  qqNotifyTextLimit: { min: 50, max: 4000, integer: true },
  qqNlConfirmTtlSeconds: { min: 10, max: 3600, integer: false },
  qqChatMaxChars: { min: 50, max: 2000, integer: true },
  qqChatMinIntervalSeconds: { min: 0, max: 300, integer: false },
  qqChatGroupPerMinute: { min: 1, max: 300, integer: true },
  wecomWsHeartbeatSeconds: { min: 5, max: 300, integer: false },
  wecomMaxSendAttempts: { min: 1, max: 3, integer: true },
  wecomSendTimeoutSeconds: { min: 1, max: 120, integer: false },
  wecomNotifyTextLimit: { min: 50, max: 20480, integer: true },
  wecomNlConfirmTtlSeconds: { min: 10, max: 3600, integer: false },
  wecomChatMaxChars: { min: 50, max: 2000, integer: true },
  wecomChatMinIntervalSeconds: { min: 0, max: 300, integer: false },
  wecomChatGroupPerMinute: { min: 1, max: 300, integer: true },
  wechatNotifyTextLimit: { min: 50, max: 4000, integer: true },
  wechatNlConfirmTtlSeconds: { min: 10, max: 3600, integer: false },
  replyReportWindowSeconds: { min: 0, max: 3600, integer: false },
  sessionHistoryLimit: { min: 1, max: 100, integer: true },
  playbookMaxEntries: { min: 1, max: 500, integer: true },
  playbookInjectChars: { min: 100, max: 5000, integer: true },
  maxReplyChars: { min: 20, max: 2000, integer: true },
  autoReplyRateLimitPerMinute: { min: 0, max: 600, integer: true },
  agentToolMaxSteps: { min: 1, max: 12, integer: true },
  humanlikeMsPerChar: { min: 0, max: 500, integer: true },
  humanlikeMinDelayMs: { min: 0, max: 10000, integer: true },
  humanlikeMaxDelayMs: { min: 0, max: 30000, integer: true },
  xianyuCookieTtlHours: { min: 0, max: 720, integer: false },
  dashboardTimeoutSeconds: { min: 5, max: 300, integer: false },
} as const;

type NumberConfigKey = keyof typeof NUMBER_RULES;

/**
 * 配置与密钥存储（AGENTS.md §12）：
 * - 非敏感项存 `<dataDir>/config.json`；
 * - 敏感项（LLM API Key、QQ Bot Secret、管理密码哈希）经 `safeStorage` 加密存 `<dataDir>/secrets.bin`；
 * - 绝不写 `.env`，绝不明文落盘敏感项。
 */
export class ConfigStore {
  private readonly configPath: string;
  private readonly secretsPath: string;

  constructor(
    private readonly dataDir: string,
    private readonly cipher: SecretCipher,
  ) {
    this.configPath = path.join(dataDir, 'config.json');
    this.secretsPath = path.join(dataDir, 'secrets.bin');
  }

  readConfig(): AppConfig {
    if (!existsSync(this.configPath)) return { ...DEFAULT_APP_CONFIG };
    try {
      const raw = JSON.parse(readFileSync(this.configPath, 'utf8')) as Record<string, unknown>;
      return sanitizeStoredConfig(raw);
    } catch {
      return { ...DEFAULT_APP_CONFIG };
    }
  }

  readSnapshot(): ConfigSnapshot {
    const secrets = this.readSecrets();
    return {
      config: this.readConfig(),
      secrets: toSecretStatus(secrets),
    };
  }

  save(payload: ConfigSavePayload): ConfigSnapshot {
    const current = this.readConfig();
    const nextConfig = mergeAndValidateConfig(current, payload.config);
    const secrets = this.readSecrets();
    let secretsDirty = false;
    if (payload.secrets?.llmApiKey !== undefined && payload.secrets.llmApiKey.trim() !== '') {
      secrets.llmApiKey = payload.secrets.llmApiKey.trim();
      secretsDirty = true;
    }
    if (payload.secrets?.qqBotSecret !== undefined && payload.secrets.qqBotSecret.trim() !== '') {
      secrets.qqBotSecret = payload.secrets.qqBotSecret.trim();
      secretsDirty = true;
    }
    for (const secretKey of [
      'wecomBotSecret',
      'wecomWebhookUrl',
      'wecomCallbackToken',
      'wecomCallbackEncodingAesKey',
      'wechatNotifyTargets',
      'wechatAdminUserIds',
    ] as const) {
      const incoming = payload.secrets?.[secretKey];
      if (incoming !== undefined && incoming.trim() !== '') {
        secrets[secretKey] = incoming.trim();
        secretsDirty = true;
      }
    }
    if (payload.secrets?.llmProviderKeys !== undefined) {
      const providerKeys = validateProviderKeys(
        payload.secrets.llmProviderKeys,
        nextConfig.llmProvidersJson,
      );
      if (Object.keys(providerKeys).length > 0) {
        secrets.llmProviderKeys = {
          ...(secrets.llmProviderKeys ?? {}),
          ...providerKeys,
        };
        secretsDirty = true;
      }
    }
    if (
      payload.secrets?.embeddingApiKey !== undefined &&
      payload.secrets.embeddingApiKey.trim() !== ''
    ) {
      secrets.embeddingApiKey = payload.secrets.embeddingApiKey.trim();
      secretsDirty = true;
    }
    if (payload.secrets?.mcpAuthHeaders !== undefined) {
      const mcpAuthHeaders = validateMcpAuthHeaders(
        payload.secrets.mcpAuthHeaders,
        nextConfig.mcpServersJson,
      );
      if (Object.keys(mcpAuthHeaders).length > 0) {
        secrets.mcpAuthHeaders = {
          ...(secrets.mcpAuthHeaders ?? {}),
          ...mcpAuthHeaders,
        };
        secretsDirty = true;
      }
    }
    validateWechatConfiguration(nextConfig, secrets);

    mkdirSync(this.dataDir, { recursive: true });
    writeFileSync(this.configPath, `${JSON.stringify(nextConfig, null, 2)}\n`, 'utf8');
    if (secretsDirty) {
      this.writeSecrets(secrets);
    }

    return { config: nextConfig, secrets: toSecretStatus(secrets) };
  }

  getAdminPasswordHash(): string | null {
    return this.readSecrets().adminPasswordHash ?? null;
  }

  setAdminPasswordHash(hash: string): void {
    const secrets = this.readSecrets();
    secrets.adminPasswordHash = hash;
    this.writeSecrets(secrets);
  }

  getAuthRecovery(): { question: string; answerHash: string } | null {
    const secrets = this.readSecrets();
    if (!secrets.recoveryQuestion || !secrets.recoveryAnswerHash) return null;
    return { question: secrets.recoveryQuestion, answerHash: secrets.recoveryAnswerHash };
  }

  setAuthRecovery(question: string, answerHash: string): void {
    const secrets = this.readSecrets();
    secrets.recoveryQuestion = question;
    secrets.recoveryAnswerHash = answerHash;
    this.writeSecrets(secrets);
  }

  isTrustedDevice(): boolean {
    return this.readSecrets().trustedDevice === true;
  }

  setTrustedDevice(trusted: boolean): void {
    const secrets = this.readSecrets();
    if (trusted) secrets.trustedDevice = true;
    else delete secrets.trustedDevice;
    this.writeSecrets(secrets);
  }

  getAuthLockout(): {
    failedAttempts: number;
    lockoutCount: number;
    lockedUntil: number | null;
  } | null {
    return this.readSecrets().authLockout ?? null;
  }

  setAuthLockout(state: {
    failedAttempts: number;
    lockoutCount: number;
    lockedUntil: number | null;
  } | null): void {
    const secrets = this.readSecrets();
    if (state) secrets.authLockout = state;
    else delete secrets.authLockout;
    this.writeSecrets(secrets);
  }

  /** 仅主进程内部使用（QQ 测试连接），绝不返回给渲染进程 */
  getQqBotSecret(): string {
    return this.readSecrets().qqBotSecret ?? '';
  }

  /**
   * 仅主进程内部使用（代取供应商 /models 列表）：
   * 优先返回该 api_key_env 的独立密钥，否则回退单供应商 LLM_API_KEY；绝不返回给渲染进程。
   */
  getProviderApiKey(envName: string): string {
    const secrets = this.readSecretsSafe();
    const name = envName.trim();
    if (name) {
      const providerKey = secrets.llmProviderKeys?.[name]?.trim();
      if (providerKey) return providerKey;
    }
    return secrets.llmApiKey?.trim() ?? '';
  }

  /**
   * 判断某个供应商是否已保存了可用于该 URL 的密钥。
   * 多供应商模式要求 base_url 与已保存配置一致（避免渲染层把已存 Key 指向任意主机）；
   * 单供应商模式只有主 llmBaseUrl 匹配时才允许复用顶层 LLM_API_KEY。
   */
  hasProviderKeyFor(envName: string, baseUrl: string): boolean {
    const cfg = this.readConfig();
    const target = normalizeEndpointUrl(baseUrl);
    if (!target) return false;
    const name = envName.trim();
    if (name) {
      if (!cfg.llmProvidersJson.trim()) return false;
      try {
        const parsed: unknown = JSON.parse(cfg.llmProvidersJson);
        if (!Array.isArray(parsed)) return false;
        const matched = parsed.some((item) => {
          if (typeof item !== 'object' || item === null) return false;
          const rec = item as Record<string, unknown>;
          return (
            rec.api_key_env === name &&
            typeof rec.base_url === 'string' &&
            normalizeEndpointUrl(rec.base_url) === target
          );
        });
        if (!matched) return false;
      } catch {
        return false;
      }
      return Boolean(this.getProviderApiKey(name));
    }
    return Boolean(cfg.llmBaseUrl) && normalizeEndpointUrl(cfg.llmBaseUrl) === target
      ? Boolean(this.getProviderApiKey(''))
      : false;
  }

  /**
   * 构造注入给 Python 子进程的环境变量（AGENTS.md §12）：
   * 只在内存中传递，不写 `.env`；空路径不覆盖打包态默认路径。
   */
  toBackendEnv(): Record<string, string> {
    const cfg = this.readConfig();
    const secrets = this.readSecretsSafe();
    const env: Record<string, string> = {
      LLM_MODEL: cfg.llmModel,
      LLM_TIMEOUT_SECONDS: String(cfg.llmTimeoutSeconds),
      LLM_EXTRA_BODY: cfg.llmExtraBody,
      QQ_ALLOW_ALL_GROUP_MEMBERS: String(cfg.qqAllowAllGroupMembers),
      QQ_WS_ENABLED: String(cfg.qqWsEnabled),
      QQ_WS_INTENTS: String(cfg.qqWsIntents),
      QQ_MAX_SEND_ATTEMPTS: String(cfg.qqMaxSendAttempts),
      QQ_SEND_TIMEOUT_SECONDS: String(cfg.qqSendTimeoutSeconds),
      QQ_NOTIFY_TEXT_LIMIT: String(cfg.qqNotifyTextLimit),
      QQ_NL_ENABLED: String(cfg.qqNlEnabled),
      QQ_NL_CONFIRM_TTL_SECONDS: String(cfg.qqNlConfirmTtlSeconds),
      QQ_CHAT_ENABLED: String(cfg.qqChatEnabled),
      QQ_CHAT_CONTEXT_ENABLED: String(cfg.qqChatContextEnabled),
      QQ_CHAT_MAX_CHARS: String(cfg.qqChatMaxChars),
      QQ_CHAT_MIN_INTERVAL_SECONDS: String(cfg.qqChatMinIntervalSeconds),
      QQ_CHAT_GROUP_PER_MINUTE: String(cfg.qqChatGroupPerMinute),
      WECOM_ALLOW_ALL_GROUP_MEMBERS: String(cfg.wecomAllowAllGroupMembers),
      WECOM_WS_ENABLED: String(cfg.wecomWsEnabled),
      WECOM_WS_HEARTBEAT_SECONDS: String(cfg.wecomWsHeartbeatSeconds),
      WECOM_NOTIFY_TRANSPORT: cfg.wecomNotifyTransport,
      WECOM_MAX_SEND_ATTEMPTS: String(cfg.wecomMaxSendAttempts),
      WECOM_SEND_TIMEOUT_SECONDS: String(cfg.wecomSendTimeoutSeconds),
      WECOM_NOTIFY_TEXT_LIMIT: String(cfg.wecomNotifyTextLimit),
      WECOM_NL_ENABLED: String(cfg.wecomNlEnabled),
      WECOM_NL_CONFIRM_TTL_SECONDS: String(cfg.wecomNlConfirmTtlSeconds),
      WECOM_CHAT_ENABLED: String(cfg.wecomChatEnabled),
      WECOM_CHAT_CONTEXT_ENABLED: String(cfg.wecomChatContextEnabled),
      WECOM_CHAT_MAX_CHARS: String(cfg.wecomChatMaxChars),
      WECOM_CHAT_MIN_INTERVAL_SECONDS: String(cfg.wecomChatMinIntervalSeconds),
      WECOM_CHAT_GROUP_PER_MINUTE: String(cfg.wecomChatGroupPerMinute),
      WECHAT_NOTIFY_TEXT_LIMIT: String(cfg.wechatNotifyTextLimit),
      WECHAT_ALLOW_ALL_MEMBERS: String(cfg.wechatAllowAllMembers),
      WECHAT_NL_ENABLED: String(cfg.wechatNlEnabled),
      WECHAT_NL_CONFIRM_TTL_SECONDS: String(cfg.wechatNlConfirmTtlSeconds),
      REPLY_REPORT_WINDOW_SECONDS: String(cfg.replyReportWindowSeconds),
      XIANYU_BACKEND: cfg.xianyuBackend,
      SESSION_BACKEND: cfg.sessionBackend,
      SESSION_HISTORY_LIMIT: String(cfg.sessionHistoryLimit),
      DAILY_SUMMARY_AT: cfg.dailySummaryAt,
      LEARNING_ENABLED: String(cfg.learningEnabled),
      PLAYBOOK_MAX_ENTRIES: String(cfg.playbookMaxEntries),
      PLAYBOOK_INJECT_CHARS: String(cfg.playbookInjectChars),
      MAX_REPLY_CHARS: String(cfg.maxReplyChars),
      AUTO_REPLY_RATE_LIMIT_PER_MINUTE: String(cfg.autoReplyRateLimitPerMinute),
      AGENT_TOOL_CALLING_ENABLED: String(cfg.agentToolCallingEnabled),
      AGENT_TOOL_MAX_STEPS: String(cfg.agentToolMaxSteps),
      MCP_SERVERS_JSON: cfg.mcpServersJson,
      AGENT_PERSONAS_JSON: cfg.agentPersonasJson,
      EMBEDDING_BASE_URL: cfg.embeddingBaseUrl,
      EMBEDDING_MODEL: cfg.embeddingModel,
      HUMANLIKE_TYPING_ENABLED: String(cfg.humanlikeTypingEnabled),
      HUMANLIKE_MS_PER_CHAR: String(cfg.humanlikeMsPerChar),
      HUMANLIKE_MIN_DELAY_MS: String(cfg.humanlikeMinDelayMs),
      HUMANLIKE_MAX_DELAY_MS: String(cfg.humanlikeMaxDelayMs),
      HUMANLIKE_SPLIT_REPLY_ENABLED: String(cfg.humanlikeSplitReplyEnabled),
      VISION_UNDERSTANDING_ENABLED: String(cfg.visionUnderstandingEnabled),
      XIANYU_COOKIE_TTL_HOURS: String(cfg.xianyuCookieTtlHours),
      DASHBOARD_ENABLED: String(cfg.dashboardEnabled),
      DASHBOARD_TIMEOUT_SECONDS: String(cfg.dashboardTimeoutSeconds),
      DASHBOARD_HEADLESS: String(cfg.dashboardHeadless),
    };
    if (cfg.dashboardUrl) env.DASHBOARD_URL = cfg.dashboardUrl;
    if (cfg.llmBaseUrl) env.LLM_BASE_URL = cfg.llmBaseUrl;
    if (cfg.llmProvidersJson) env.LLM_PROVIDERS_JSON = cfg.llmProvidersJson;
    if (cfg.llmProvider) env.LLM_PROVIDER = cfg.llmProvider;
    if (secrets.llmApiKey) env.LLM_API_KEY = secrets.llmApiKey;
    if (secrets.embeddingApiKey) env.EMBEDDING_API_KEY = secrets.embeddingApiKey;
    for (const [envName, value] of Object.entries(secrets.llmProviderKeys ?? {})) {
      if (isProviderEnvName(envName) && value) env[envName] = value;
    }
    for (const [envName, value] of Object.entries(secrets.mcpAuthHeaders ?? {})) {
      if (isProviderEnvName(envName) && value) env[envName] = value;
    }
    if (cfg.qqBotAppId) env.QQ_BOT_APPID = cfg.qqBotAppId;
    if (secrets.qqBotSecret) env.QQ_BOT_SECRET = secrets.qqBotSecret;
    if (cfg.qqTargetGroupOpenid) env.QQ_TARGET_GROUP_OPENID = cfg.qqTargetGroupOpenid;
    if (cfg.qqAdminUserIds) env.QQ_ADMIN_USER_IDS = cfg.qqAdminUserIds;
    if (cfg.qqApiBase) env.QQ_API_BASE = cfg.qqApiBase;
    if (cfg.qqTokenUrl) env.QQ_TOKEN_URL = cfg.qqTokenUrl;
    if (cfg.qqWsUrl) env.QQ_WS_URL = cfg.qqWsUrl;
    if (cfg.wecomBotId) env.WECOM_BOT_ID = cfg.wecomBotId;
    if (secrets.wecomBotSecret) env.WECOM_BOT_SECRET = secrets.wecomBotSecret;
    if (cfg.wecomTargetChatId) env.WECOM_TARGET_CHAT_ID = cfg.wecomTargetChatId;
    if (cfg.wecomAdminUserIds) env.WECOM_ADMIN_USER_IDS = cfg.wecomAdminUserIds;
    if (cfg.wecomWsUrl) env.WECOM_WS_URL = cfg.wecomWsUrl;
    if (secrets.wecomWebhookUrl) env.WECOM_WEBHOOK_URL = secrets.wecomWebhookUrl;
    if (secrets.wecomCallbackToken) env.WECOM_CALLBACK_TOKEN = secrets.wecomCallbackToken;
    if (secrets.wecomCallbackEncodingAesKey) {
      env.WECOM_CALLBACK_ENCODING_AES_KEY = secrets.wecomCallbackEncodingAesKey;
    }
    if (cfg.wecomCallbackReceiveId) env.WECOM_CALLBACK_RECEIVE_ID = cfg.wecomCallbackReceiveId;
    if (secrets.wechatNotifyTargets) env.WECHAT_NOTIFY_TARGETS = secrets.wechatNotifyTargets;
    if (secrets.wechatAdminUserIds) env.WECHAT_ADMIN_USER_IDS = secrets.wechatAdminUserIds;
    if (cfg.redisUrl) env.REDIS_URL = cfg.redisUrl;
    if (cfg.replyRulesPath) env.REPLY_RULES_PATH = cfg.replyRulesPath;
    if (cfg.auditLogPath) env.AUDIT_LOG_PATH = cfg.auditLogPath;
    if (cfg.learningDataDir) env.LEARNING_DATA_DIR = cfg.learningDataDir;
    return env;
  }

  private readSecrets(): EncryptedSecrets {
    if (!existsSync(this.secretsPath)) return {};
    if (!this.cipher.isEncryptionAvailable()) throw new StorageUnavailableError();
    try {
      const encrypted = readFileSync(this.secretsPath);
      const plain = this.cipher.decryptString(encrypted);
      const parsed: unknown = JSON.parse(plain);
      if (typeof parsed !== 'object' || parsed === null) throw new StorageCorruptError();
      const raw = parsed as Record<string, unknown>;
      const providerKeys: Record<string, string> = {};
      if (typeof raw.llmProviderKeys === 'object' && raw.llmProviderKeys !== null) {
        for (const [name, value] of Object.entries(raw.llmProviderKeys)) {
          if (isProviderEnvName(name) && typeof value === 'string' && value.trim() !== '') {
            providerKeys[name] = value;
          }
        }
      }
      const mcpAuthHeaders: Record<string, string> = {};
      if (typeof raw.mcpAuthHeaders === 'object' && raw.mcpAuthHeaders !== null) {
        for (const [name, value] of Object.entries(raw.mcpAuthHeaders)) {
          if (isProviderEnvName(name) && typeof value === 'string' && value.trim() !== '') {
            mcpAuthHeaders[name] = value;
          }
        }
      }
      const rawLockout =
        typeof raw.authLockout === 'object' && raw.authLockout !== null
          ? (raw.authLockout as Record<string, unknown>)
          : null;
      const authLockout =
        rawLockout &&
        typeof rawLockout.failedAttempts === 'number' &&
        Number.isInteger(rawLockout.failedAttempts) &&
        rawLockout.failedAttempts >= 0 &&
        typeof rawLockout.lockoutCount === 'number' &&
        Number.isInteger(rawLockout.lockoutCount) &&
        rawLockout.lockoutCount >= 0 &&
        (rawLockout.lockedUntil === null ||
          (typeof rawLockout.lockedUntil === 'number' &&
            Number.isFinite(rawLockout.lockedUntil)))
          ? {
              failedAttempts: rawLockout.failedAttempts,
              lockoutCount: rawLockout.lockoutCount,
              lockedUntil: rawLockout.lockedUntil as number | null,
            }
          : undefined;
      return {
        llmApiKey: typeof raw.llmApiKey === 'string' ? raw.llmApiKey : undefined,
        qqBotSecret: typeof raw.qqBotSecret === 'string' ? raw.qqBotSecret : undefined,
        wecomBotSecret: typeof raw.wecomBotSecret === 'string' ? raw.wecomBotSecret : undefined,
        wecomWebhookUrl: typeof raw.wecomWebhookUrl === 'string' ? raw.wecomWebhookUrl : undefined,
        wecomCallbackToken:
          typeof raw.wecomCallbackToken === 'string' ? raw.wecomCallbackToken : undefined,
        wecomCallbackEncodingAesKey:
          typeof raw.wecomCallbackEncodingAesKey === 'string'
            ? raw.wecomCallbackEncodingAesKey
            : undefined,
        wechatNotifyTargets:
          typeof raw.wechatNotifyTargets === 'string' ? raw.wechatNotifyTargets : undefined,
        wechatAdminUserIds:
          typeof raw.wechatAdminUserIds === 'string' ? raw.wechatAdminUserIds : undefined,
        adminPasswordHash:
          typeof raw.adminPasswordHash === 'string' ? raw.adminPasswordHash : undefined,
        recoveryQuestion:
          typeof raw.recoveryQuestion === 'string' ? raw.recoveryQuestion : undefined,
        recoveryAnswerHash:
          typeof raw.recoveryAnswerHash === 'string' ? raw.recoveryAnswerHash : undefined,
        trustedDevice: raw.trustedDevice === true ? true : undefined,
        ...(authLockout ? { authLockout } : {}),
        embeddingApiKey:
          typeof raw.embeddingApiKey === 'string' ? raw.embeddingApiKey : undefined,
        ...(Object.keys(providerKeys).length > 0 ? { llmProviderKeys: providerKeys } : {}),
        ...(Object.keys(mcpAuthHeaders).length > 0 ? { mcpAuthHeaders } : {}),
      };
    } catch (error) {
      if (error instanceof StorageUnavailableError || error instanceof StorageCorruptError) {
        throw error;
      }
      throw new StorageCorruptError();
    }
  }

  private readSecretsSafe(): EncryptedSecrets {
    try {
      return this.readSecrets();
    } catch (error) {
      if (error instanceof StorageCorruptError || error instanceof StorageUnavailableError) {
        throw error;
      }
      throw new StorageCorruptError();
    }
  }

  private writeSecrets(secrets: EncryptedSecrets): void {
    if (!this.cipher.isEncryptionAvailable()) throw new StorageUnavailableError();
    mkdirSync(this.dataDir, { recursive: true });
    const encrypted = this.cipher.encryptString(JSON.stringify(secrets));
    writeFileSync(this.secretsPath, encrypted);
  }
}

function toSecretStatus(secrets: EncryptedSecrets): SecretStatus {
  const providerKeys = Object.fromEntries(
    Object.entries(secrets.llmProviderKeys ?? {}).map(([name, value]) => [name, Boolean(value)]),
  );
  const mcpAuthHeaders = Object.fromEntries(
    Object.entries(secrets.mcpAuthHeaders ?? {}).map(([name, value]) => [name, Boolean(value)]),
  );
  return {
    llmApiKeyConfigured: Boolean(secrets.llmApiKey),
    qqBotSecretConfigured: Boolean(secrets.qqBotSecret),
    wecomBotSecretConfigured: Boolean(secrets.wecomBotSecret),
    wecomWebhookUrlConfigured: Boolean(secrets.wecomWebhookUrl),
    wecomCallbackTokenConfigured: Boolean(secrets.wecomCallbackToken),
    wecomCallbackEncodingAesKeyConfigured: Boolean(secrets.wecomCallbackEncodingAesKey),
    wechatNotifyTargetsConfigured: Boolean(secrets.wechatNotifyTargets),
    wechatAdminUserIdsConfigured: Boolean(secrets.wechatAdminUserIds),
    embeddingApiKeyConfigured: Boolean(secrets.embeddingApiKey),
    // 没有声明任何供应商密钥时省略该字段，保持旧快照形状不变
    ...(Object.keys(providerKeys).length > 0 ? { llmProviderKeysConfigured: providerKeys } : {}),
    ...(Object.keys(mcpAuthHeaders).length > 0
      ? { mcpAuthHeadersConfigured: mcpAuthHeaders }
      : {}),
  };
}

const PROVIDER_ENV_NAME = /^[A-Z][A-Z0-9_]{0,127}$/;

/** 归一化供应商 base_url：去掉末尾斜杠与兼容路径，用于保存密钥与请求 URL 的绑定比较。 */
export function normalizeEndpointUrl(raw: string): string | null {
  const text = raw.trim();
  if (!text) return null;
  try {
    const url = new URL(text);
    if (url.username || url.password) return null;
    let pathname = url.pathname.replace(/\/+$/, '');
    if (pathname.endsWith('/chat/completions')) {
      pathname = pathname.slice(0, -'/chat/completions'.length);
    } else if (pathname.endsWith('/models')) {
      pathname = pathname.slice(0, -'/models'.length);
    }
    url.pathname = pathname || '/';
    url.search = '';
    url.hash = '';
    return url.toString().replace(/\/+$/, '');
  } catch {
    return null;
  }
}

function isProviderEnvName(value: string): boolean {
  return PROVIDER_ENV_NAME.test(value);
}

function validateProviderKeys(
  rawKeys: Record<string, string>,
  providersJson: string,
): Record<string, string> {
  let providerEnvNames = new Set<string>();
  if (providersJson.trim()) {
    try {
      const parsed: unknown = JSON.parse(providersJson);
      if (!Array.isArray(parsed)) throw new ConfigValidationError('多供应商配置必须为 JSON 数组');
      providerEnvNames = new Set(
        parsed.flatMap((item) => {
          if (typeof item !== 'object' || item === null) return [];
          const envName = (item as Record<string, unknown>).api_key_env;
          return typeof envName === 'string' && isProviderEnvName(envName) ? [envName] : [];
        }),
      );
    } catch (error) {
      if (error instanceof ConfigValidationError) throw error;
      throw new ConfigValidationError('多供应商配置不是合法 JSON');
    }
  }

  const result: Record<string, string> = {};
  for (const [envName, value] of Object.entries(rawKeys)) {
    if (!isProviderEnvName(envName) || !providerEnvNames.has(envName)) {
      throw new ConfigValidationError(`供应商密钥环境变量未在配置中声明: ${envName}`);
    }
    if (typeof value !== 'string' || value.length > 4096) {
      throw new ConfigValidationError(`供应商密钥格式不合法: ${envName}`);
    }
    if (value.trim()) result[envName] = value.trim();
  }
  return result;
}

function validateMcpAuthHeaders(
  rawHeaders: Record<string, string>,
  mcpServersJson: string,
): Record<string, string> {
  let declaredEnvNames = new Set<string>();
  if (mcpServersJson.trim()) {
    try {
      const parsed: unknown = JSON.parse(mcpServersJson);
      if (!Array.isArray(parsed)) throw new ConfigValidationError('MCP Server 配置必须为 JSON 数组');
      declaredEnvNames = new Set(
        parsed.flatMap((item) => {
          if (typeof item !== 'object' || item === null) return [];
          const envName = (item as Record<string, unknown>).auth_header_env;
          return typeof envName === 'string' && isProviderEnvName(envName) ? [envName] : [];
        }),
      );
    } catch (error) {
      if (error instanceof ConfigValidationError) throw error;
      throw new ConfigValidationError('MCP Server 配置不是合法 JSON');
    }
  }

  const result: Record<string, string> = {};
  for (const [envName, value] of Object.entries(rawHeaders)) {
    if (!isProviderEnvName(envName) || !declaredEnvNames.has(envName)) {
      throw new ConfigValidationError(`MCP 鉴权头环境变量未在配置中声明: ${envName}`);
    }
    if (typeof value !== 'string' || value.length > 4096) {
      throw new ConfigValidationError(`MCP 鉴权头格式不合法: ${envName}`);
    }
    if (value.trim()) result[envName] = value.trim();
  }
  return result;
}

function sanitizeStoredConfig(raw: Record<string, unknown>): AppConfig {
  const cfg: AppConfig = { ...DEFAULT_APP_CONFIG };

  for (const key of Object.keys(STRING_LIMITS) as StringConfigKey[]) {
    const val = raw[key];
    if (typeof val === 'string') cfg[key] = val;
  }
  for (const key of BOOL_KEYS) {
    const val = raw[key];
    if (typeof val === 'boolean') cfg[key] = val;
  }
  for (const key of Object.keys(NUMBER_RULES) as NumberConfigKey[]) {
    const val = raw[key];
    if (typeof val === 'number' && Number.isFinite(val)) cfg[key] = val;
  }
  if (raw.xianyuBackend === 'mock' || raw.xianyuBackend === 'pyxianyu') {
    cfg.xianyuBackend = raw.xianyuBackend;
  }
  if (raw.sessionBackend === 'memory' || raw.sessionBackend === 'sqlite' || raw.sessionBackend === 'redis') {
    // 旧桌面默认 memory 自动升级为本地持久化；后端独立开发仍可显式使用 memory。
    cfg.sessionBackend = raw.sessionBackend === 'memory' ? 'sqlite' : raw.sessionBackend;
  }
  if (
    raw.wecomNotifyTransport === 'auto' ||
    raw.wecomNotifyTransport === 'webhook' ||
    raw.wecomNotifyTransport === 'bot'
  ) {
    cfg.wecomNotifyTransport = raw.wecomNotifyTransport;
  }
  if (typeof raw.dailySummaryAt === 'string' && TIME_PATTERN.test(raw.dailySummaryAt)) {
    cfg.dailySummaryAt = raw.dailySummaryAt;
  }
  if (!cfg.llmModel.trim()) cfg.llmModel = DEFAULT_APP_CONFIG.llmModel;
  if (!cfg.qqApiBase.trim()) cfg.qqApiBase = DEFAULT_APP_CONFIG.qqApiBase;
  if (!cfg.qqTokenUrl.trim()) cfg.qqTokenUrl = DEFAULT_APP_CONFIG.qqTokenUrl;
  if (!cfg.qqWsUrl.trim()) cfg.qqWsUrl = DEFAULT_APP_CONFIG.qqWsUrl;
  if (!cfg.wecomWsUrl.trim()) cfg.wecomWsUrl = DEFAULT_APP_CONFIG.wecomWsUrl;

  return cfg;
}

function mergeAndValidateConfig(current: AppConfig, patch: Partial<AppConfig>): AppConfig {
  const next: AppConfig = { ...current };

  for (const key of Object.keys(STRING_LIMITS) as StringConfigKey[]) {
    const value = patch[key];
    if (value !== undefined) {
      if (typeof value !== 'string' || value.length > STRING_LIMITS[key]) {
        throw new ConfigValidationError(`字段 ${key} 格式不合法`);
      }
      next[key] = value.trim();
    }
  }

  for (const key of BOOL_KEYS) {
    const value = patch[key];
    if (value !== undefined) {
      if (typeof value !== 'boolean') {
        throw new ConfigValidationError(`字段 ${key} 必须为布尔值`);
      }
      next[key] = value;
    }
  }

  for (const key of Object.keys(NUMBER_RULES) as NumberConfigKey[]) {
    const value = patch[key];
    if (value !== undefined) {
      const rule = NUMBER_RULES[key];
      if (
        typeof value !== 'number' ||
        !Number.isFinite(value) ||
        (rule.integer && !Number.isInteger(value)) ||
        value < rule.min ||
        value > rule.max
      ) {
        throw new ConfigValidationError(`字段 ${key} 超出允许范围`);
      }
      next[key] = value;
    }
  }

  if (patch.xianyuBackend !== undefined) {
    if (patch.xianyuBackend !== 'mock' && patch.xianyuBackend !== 'pyxianyu') {
      throw new ConfigValidationError('闲鱼通道不合法');
    }
    next.xianyuBackend = patch.xianyuBackend;
  }

  if (patch.sessionBackend !== undefined) {
    if (patch.sessionBackend !== 'memory' && patch.sessionBackend !== 'sqlite' && patch.sessionBackend !== 'redis') {
      throw new ConfigValidationError('会话后端不合法');
    }
    next.sessionBackend = patch.sessionBackend;
  }

  if (patch.wecomNotifyTransport !== undefined) {
    if (
      patch.wecomNotifyTransport !== 'auto' &&
      patch.wecomNotifyTransport !== 'webhook' &&
      patch.wecomNotifyTransport !== 'bot'
    ) {
      throw new ConfigValidationError('企业微信通知传输方式不合法');
    }
    next.wecomNotifyTransport = patch.wecomNotifyTransport;
  }

  if (patch.dailySummaryAt !== undefined) {
    if (typeof patch.dailySummaryAt !== 'string' || !TIME_PATTERN.test(patch.dailySummaryAt)) {
      throw new ConfigValidationError('每日总结时间需为 HH:MM 格式');
    }
    next.dailySummaryAt = patch.dailySummaryAt;
  }

  if (next.llmExtraBody) {
    try {
      const parsed: unknown = JSON.parse(next.llmExtraBody);
      if (typeof parsed !== 'object' || parsed === null || Array.isArray(parsed)) {
        throw new ConfigValidationError('LLM 附加请求参数必须为 JSON 对象');
      }
    } catch (error) {
      if (error instanceof ConfigValidationError) throw error;
      throw new ConfigValidationError('LLM 附加请求参数不是合法 JSON');
    }
  }

  if (next.llmProvidersJson) {
    try {
      const parsed: unknown = JSON.parse(next.llmProvidersJson);
      if (!Array.isArray(parsed)) {
        throw new ConfigValidationError('多供应商配置必须为 JSON 数组');
      }
    } catch (error) {
      if (error instanceof ConfigValidationError) throw error;
      throw new ConfigValidationError('多供应商配置不是合法 JSON');
    }
  }

  if (next.mcpServersJson) {
    try {
      const parsed: unknown = JSON.parse(next.mcpServersJson);
      if (!Array.isArray(parsed)) {
        throw new ConfigValidationError('MCP Server 配置必须为 JSON 数组');
      }
    } catch (error) {
      if (error instanceof ConfigValidationError) throw error;
      throw new ConfigValidationError('MCP Server 配置不是合法 JSON');
    }
  }

  if (next.agentPersonasJson) {
    try {
      const parsed: unknown = JSON.parse(next.agentPersonasJson);
      if (!Array.isArray(parsed)) {
        throw new ConfigValidationError('场景人设配置必须为 JSON 数组');
      }
    } catch (error) {
      if (error instanceof ConfigValidationError) throw error;
      throw new ConfigValidationError('场景人设配置不是合法 JSON');
    }
  }

  if (!next.llmModel) next.llmModel = DEFAULT_APP_CONFIG.llmModel;
  if (!next.qqApiBase) next.qqApiBase = DEFAULT_APP_CONFIG.qqApiBase;
  if (!next.qqTokenUrl) next.qqTokenUrl = DEFAULT_APP_CONFIG.qqTokenUrl;
  if (!next.qqWsUrl) next.qqWsUrl = DEFAULT_APP_CONFIG.qqWsUrl;
  if (!next.wecomWsUrl) next.wecomWsUrl = DEFAULT_APP_CONFIG.wecomWsUrl;

  return next;
}

/**
 * 个人微信配置约束：未启用时允许全空，启用后必须有通知目标。
 * 目标与管理员标识只在加密 secrets 中处理，错误信息不回显其内容。
 */
function validateWechatConfiguration(config: AppConfig, secrets: EncryptedSecrets): void {
  const targets = secrets.wechatNotifyTargets?.trim() ?? '';
  const adminIds = secrets.wechatAdminUserIds?.trim() ?? '';
  if (!targets && !adminIds && !config.wechatAllowAllMembers) return;
  if (!targets) {
    throw new ConfigValidationError('个人微信配置不完整：需填写通知目标');
  }
  if (targets.length > 4096 || adminIds.length > 2048) {
    throw new ConfigValidationError('个人微信配置长度超出限制');
  }

  let targetCount = 0;
  for (const piece of targets.split(',')) {
    const item = piece.trim();
    if (!item) continue;
    const separator = item.indexOf(':');
    if (separator <= 0) {
      throw new ConfigValidationError(
        '个人微信通知目标格式错误，应为 room:<群> 或 contact:<联系人>',
      );
    }
    const kind = item.slice(0, separator).trim().toLowerCase();
    const value = item.slice(separator + 1).trim();
    if (
      (kind !== 'room' && kind !== 'group' && kind !== 'contact') ||
      !value ||
      value.length > 128
    ) {
      throw new ConfigValidationError(
        '个人微信通知目标格式错误，仅支持 room、group 或 contact 且目标不能为空或过长',
      );
    }
    targetCount += 1;
  }
  if (targetCount === 0) {
    throw new ConfigValidationError('至少配置一个个人微信通知目标');
  }
}
