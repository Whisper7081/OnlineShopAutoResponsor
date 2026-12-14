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

export class ConfigValidationError extends Error {
  constructor(message: string) {
    super(message);
    this.name = 'ConfigValidationError';
  }
}

interface EncryptedSecrets {
  llmApiKey?: string;
  qqBotSecret?: string;
  adminPasswordHash?: string;
}

const TIME_PATTERN = /^([01]\d|2[0-3]):[0-5]\d$/;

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

    mkdirSync(this.dataDir, { recursive: true });
    writeFileSync(this.configPath, `${JSON.stringify(nextConfig, null, 2)}\n`, 'utf8');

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

  /** 仅主进程内部使用（QQ 测试连接），绝不返回给渲染进程 */
  getQqBotSecret(): string {
    return this.readSecrets().qqBotSecret ?? '';
  }

  /**
   * 构造注入给 Python 子进程的环境变量（AGENTS.md §12）：
   * 只在内存中传递，不写 `.env`；空值不覆盖默认环境。
   */
  toBackendEnv(): Record<string, string> {
    const cfg = this.readConfig();
    const secrets = this.readSecretsSafe();
    const env: Record<string, string> = {
      LLM_MODEL: cfg.llmModel,
      QQ_WS_ENABLED: String(cfg.qqWsEnabled),
      QQ_NL_ENABLED: String(cfg.qqNlEnabled),
      QQ_CHAT_ENABLED: String(cfg.qqChatEnabled),
      QQ_CHAT_CONTEXT_ENABLED: String(cfg.qqChatContextEnabled),
      XIANYU_BACKEND: cfg.xianyuBackend,
      SESSION_BACKEND: cfg.sessionBackend,
      DAILY_SUMMARY_AT: cfg.dailySummaryAt,
      LEARNING_ENABLED: String(cfg.learningEnabled),
      MAX_REPLY_CHARS: String(cfg.maxReplyChars),
    };
    if (cfg.llmBaseUrl) env.LLM_BASE_URL = cfg.llmBaseUrl;
    if (secrets.llmApiKey) env.LLM_API_KEY = secrets.llmApiKey;
    if (cfg.qqBotAppId) env.QQ_BOT_APPID = cfg.qqBotAppId;
    if (secrets.qqBotSecret) env.QQ_BOT_SECRET = secrets.qqBotSecret;
    if (cfg.qqTargetGroupOpenid) env.QQ_TARGET_GROUP_OPENID = cfg.qqTargetGroupOpenid;
    if (cfg.qqAdminUserIds) env.QQ_ADMIN_USER_IDS = cfg.qqAdminUserIds;
    if (cfg.qqTokenUrl) env.QQ_TOKEN_URL = cfg.qqTokenUrl;
    if (cfg.redisUrl) env.REDIS_URL = cfg.redisUrl;
    return env;
  }

  private readSecrets(): EncryptedSecrets {
    if (!existsSync(this.secretsPath)) return {};
    if (!this.cipher.isEncryptionAvailable()) throw new StorageUnavailableError();
    try {
      const encrypted = readFileSync(this.secretsPath);
      const plain = this.cipher.decryptString(encrypted);
      const parsed: unknown = JSON.parse(plain);
      if (typeof parsed !== 'object' || parsed === null) return {};
      return parsed as EncryptedSecrets;
    } catch {
      return {};
    }
  }

  private readSecretsSafe(): EncryptedSecrets {
    try {
      return this.readSecrets();
    } catch {
      return {};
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
  return {
    llmApiKeyConfigured: Boolean(secrets.llmApiKey),
    qqBotSecretConfigured: Boolean(secrets.qqBotSecret),
  };
}

function sanitizeStoredConfig(raw: Record<string, unknown>): AppConfig {
  const cfg: AppConfig = { ...DEFAULT_APP_CONFIG };
  if (typeof raw.llmBaseUrl === 'string') cfg.llmBaseUrl = raw.llmBaseUrl;
  if (typeof raw.llmModel === 'string' && raw.llmModel.trim()) cfg.llmModel = raw.llmModel;
  if (typeof raw.qqBotAppId === 'string') cfg.qqBotAppId = raw.qqBotAppId;
  if (typeof raw.qqTargetGroupOpenid === 'string') cfg.qqTargetGroupOpenid = raw.qqTargetGroupOpenid;
  if (typeof raw.qqAdminUserIds === 'string') cfg.qqAdminUserIds = raw.qqAdminUserIds;
  if (typeof raw.qqTokenUrl === 'string' && raw.qqTokenUrl.trim()) cfg.qqTokenUrl = raw.qqTokenUrl;
  if (typeof raw.qqWsEnabled === 'boolean') cfg.qqWsEnabled = raw.qqWsEnabled;
  if (typeof raw.qqNlEnabled === 'boolean') cfg.qqNlEnabled = raw.qqNlEnabled;
  if (typeof raw.qqChatEnabled === 'boolean') cfg.qqChatEnabled = raw.qqChatEnabled;
  if (typeof raw.qqChatContextEnabled === 'boolean') cfg.qqChatContextEnabled = raw.qqChatContextEnabled;
  if (raw.xianyuBackend === 'mock' || raw.xianyuBackend === 'pyxianyu') cfg.xianyuBackend = raw.xianyuBackend;
  if (raw.sessionBackend === 'memory' || raw.sessionBackend === 'redis') cfg.sessionBackend = raw.sessionBackend;
  if (typeof raw.redisUrl === 'string') cfg.redisUrl = raw.redisUrl;
  if (typeof raw.dailySummaryAt === 'string' && TIME_PATTERN.test(raw.dailySummaryAt)) {
    cfg.dailySummaryAt = raw.dailySummaryAt;
  }
  if (typeof raw.learningEnabled === 'boolean') cfg.learningEnabled = raw.learningEnabled;
  if (typeof raw.maxReplyChars === 'number' && Number.isInteger(raw.maxReplyChars)) {
    cfg.maxReplyChars = raw.maxReplyChars;
  }
  return cfg;
}

function mergeAndValidateConfig(current: AppConfig, patch: Partial<AppConfig>): AppConfig {
  const next: AppConfig = { ...current };

  const stringKeys = [
    'llmBaseUrl',
    'llmModel',
    'qqBotAppId',
    'qqTargetGroupOpenid',
    'qqAdminUserIds',
    'qqTokenUrl',
    'redisUrl',
  ] as const;
  for (const key of stringKeys) {
    const value = patch[key];
    if (value !== undefined) {
      if (typeof value !== 'string' || value.length > 512) {
        throw new ConfigValidationError(`字段 ${key} 格式不合法`);
      }
      next[key] = value.trim();
    }
  }

  const boolKeys = [
    'qqWsEnabled',
    'qqNlEnabled',
    'qqChatEnabled',
    'qqChatContextEnabled',
    'learningEnabled',
  ] as const;
  for (const key of boolKeys) {
    const value = patch[key];
    if (value !== undefined) {
      if (typeof value !== 'boolean') {
        throw new ConfigValidationError(`字段 ${key} 必须为布尔值`);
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
    if (patch.sessionBackend !== 'memory' && patch.sessionBackend !== 'redis') {
      throw new ConfigValidationError('会话后端不合法');
    }
    next.sessionBackend = patch.sessionBackend;
  }

  if (patch.dailySummaryAt !== undefined) {
    if (typeof patch.dailySummaryAt !== 'string' || !TIME_PATTERN.test(patch.dailySummaryAt)) {
      throw new ConfigValidationError('每日总结时间需为 HH:MM 格式');
    }
    next.dailySummaryAt = patch.dailySummaryAt;
  }

  if (patch.maxReplyChars !== undefined) {
    if (
      typeof patch.maxReplyChars !== 'number' ||
      !Number.isInteger(patch.maxReplyChars) ||
      patch.maxReplyChars < 20 ||
      patch.maxReplyChars > 2000
    ) {
      throw new ConfigValidationError('回复长度上限需在 20 到 2000 之间');
    }
    next.maxReplyChars = patch.maxReplyChars;
  }

  if (!next.llmModel) next.llmModel = DEFAULT_APP_CONFIG.llmModel;
  if (!next.qqTokenUrl) next.qqTokenUrl = DEFAULT_APP_CONFIG.qqTokenUrl;

  return next;
}
