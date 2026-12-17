import { mkdtempSync, readFileSync, rmSync } from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import {
  ConfigStore,
  ConfigValidationError,
  StorageUnavailableError,
  type SecretCipher,
} from './configStore';

function createFakeCipher(available = true): SecretCipher {
  return {
    isEncryptionAvailable: () => available,
    encryptString: (plain) => Buffer.from(`enc:${plain}`, 'utf8'),
    decryptString: (buf) => {
      const text = buf.toString('utf8');
      if (!text.startsWith('enc:')) throw new Error('bad cipher');
      return text.slice(4);
    },
  };
}

describe('ConfigStore', () => {
  let tempDir: string;

  beforeEach(() => {
    tempDir = mkdtempSync(path.join(os.tmpdir(), 'xianyu-cfg-'));
  });

  afterEach(() => {
    rmSync(tempDir, { recursive: true, force: true });
  });

  it('保存非敏感配置与加密密钥，明文密钥不出现在 config.json 且不回显', () => {
    const store = new ConfigStore(tempDir, createFakeCipher());
    const snapshot = store.save({
      config: {
        llmBaseUrl: 'https://api.deepseek.com/v1',
        llmModel: 'deepseek-chat',
        qqBotAppId: '10001',
        qqWsEnabled: true,
        dailySummaryAt: '22:00',
      },
      secrets: {
        llmApiKey: 'sk-secret-123',
        qqBotSecret: 'qq-secret-456',
      },
    });

    expect(snapshot.config.llmModel).toBe('deepseek-chat');
    expect(snapshot.secrets).toEqual({
      llmApiKeyConfigured: true,
      qqBotSecretConfigured: true,
    });

    const rawConfig = readFileSync(path.join(tempDir, 'config.json'), 'utf8');
    expect(rawConfig).not.toContain('sk-secret-123');
    expect(rawConfig).not.toContain('qq-secret-456');

    const env = store.toBackendEnv();
    expect(env.LLM_API_KEY).toBe('sk-secret-123');
    expect(env.QQ_BOT_SECRET).toBe('qq-secret-456');
    expect(env.QQ_WS_ENABLED).toBe('true');
    expect(env.DAILY_SUMMARY_AT).toBe('22:00');
  });

  it('密钥留空保存时保留既有密钥', () => {
    const store = new ConfigStore(tempDir, createFakeCipher());
    store.save({ config: {}, secrets: { llmApiKey: 'sk-keep' } });
    const next = store.save({
      config: { llmModel: 'gpt-4o-mini' },
      secrets: { llmApiKey: '' },
    });
    expect(next.secrets.llmApiKeyConfigured).toBe(true);
    expect(store.toBackendEnv().LLM_API_KEY).toBe('sk-keep');
  });

  it('安全存储不可用时拒绝写入密钥', () => {
    const store = new ConfigStore(tempDir, createFakeCipher(false));
    expect(() => store.save({ config: {}, secrets: { llmApiKey: 'sk-1' } })).toThrow(
      StorageUnavailableError,
    );
  });

  it('非法配置字段抛出 ConfigValidationError', () => {
    const store = new ConfigStore(tempDir, createFakeCipher());
    expect(() => store.save({ config: { dailySummaryAt: '25:99' } })).toThrow(ConfigValidationError);
    expect(() => store.save({ config: { maxReplyChars: 5 } })).toThrow(ConfigValidationError);
    expect(() => store.save({ config: { qqMaxSendAttempts: 5 } })).toThrow(ConfigValidationError);
    expect(() => store.save({ config: { llmExtraBody: 'not-json' } })).toThrow(ConfigValidationError);
    expect(() => store.save({ config: { llmProvidersJson: '{}' } })).toThrow(ConfigValidationError);
  });

  it('多供应商独立密钥加密保存并按 api_key_env 注入环境变量', () => {
    const store = new ConfigStore(tempDir, createFakeCipher());
    const providersJson = JSON.stringify([
      { name: 'deepseek', base_url: 'https://a.test/v1', model: 'm1', api_key_env: 'DS_KEY' },
      { name: 'qwen', base_url: 'https://b.test/v1', model: 'm2', api_key_env: 'QWEN_KEY' },
    ]);

    const snapshot = store.save({
      config: { llmProvidersJson: providersJson },
      secrets: {
        llmProviderKeys: {
          DS_KEY: 'sk-ds-1',
          QWEN_KEY: 'sk-qwen-2',
        },
      },
    });

    expect(snapshot.secrets.llmProviderKeysConfigured).toEqual({
      DS_KEY: true,
      QWEN_KEY: true,
    });
    // 密钥不得出现在明文配置里
    const rawConfig = readFileSync(path.join(tempDir, 'config.json'), 'utf8');
    expect(rawConfig).not.toContain('sk-ds-1');
    expect(rawConfig).not.toContain('sk-qwen-2');

    const env = store.toBackendEnv();
    expect(env.DS_KEY).toBe('sk-ds-1');
    expect(env.QWEN_KEY).toBe('sk-qwen-2');
    // 未配置通用 key 时不应凭空产生 LLM_API_KEY
    expect(env.LLM_API_KEY).toBeUndefined();
  });

  it('未在供应商 JSON 中声明的密钥会被拒绝', () => {
    const store = new ConfigStore(tempDir, createFakeCipher());
    const providersJson = JSON.stringify([
      { name: 'deepseek', base_url: 'https://a.test/v1', model: 'm1', api_key_env: 'DS_KEY' },
    ]);

    expect(() =>
      store.save({
        config: { llmProvidersJson: providersJson },
        secrets: { llmProviderKeys: { OTHER_KEY: 'sk-x' } },
      }),
    ).toThrow(ConfigValidationError);

    expect(() =>
      store.save({
        config: { llmProvidersJson: providersJson },
        secrets: { llmProviderKeys: { 'bad-name': 'sk-x' } },
      }),
    ).toThrow(ConfigValidationError);
  });

  it('供应商密钥留空时保留既有值', () => {
    const store = new ConfigStore(tempDir, createFakeCipher());
    const providersJson = JSON.stringify([
      { name: 'deepseek', base_url: 'https://a.test/v1', model: 'm1', api_key_env: 'DS_KEY' },
    ]);
    store.save({
      config: { llmProvidersJson: providersJson },
      secrets: { llmProviderKeys: { DS_KEY: 'sk-keep' } },
    });
    const next = store.save({
      config: { llmProvidersJson: providersJson },
      secrets: { llmProviderKeys: { DS_KEY: '' } },
    });

    expect(next.secrets.llmProviderKeysConfigured?.DS_KEY).toBe(true);
    expect(store.toBackendEnv().DS_KEY).toBe('sk-keep');
  });

  it('高级环境变量全量映射至 toBackendEnv', () => {
    const store = new ConfigStore(tempDir, createFakeCipher());
    store.save({
      config: {
        llmTimeoutSeconds: 45,
        llmProvidersJson: '[{"name":"ds"}]',
        llmProvider: 'ds',
        qqApiBase: 'https://sandbox.api.sgroup.qq.com',
        qqMaxSendAttempts: 2,
        sessionHistoryLimit: 20,
        humanlikeTypingEnabled: false,
        autoReplyRateLimitPerMinute: 12,
        xianyuCookieTtlHours: 6,
        dashboardEnabled: true,
        dashboardUrl: 'https://example.com/dashboard',
        dashboardTimeoutSeconds: 60,
        dashboardHeadless: false,
        replyRulesPath: 'C:\\custom\\reply-rules.md',
      },
    });
    const env = store.toBackendEnv();
    expect(env.LLM_TIMEOUT_SECONDS).toBe('45');
    expect(env.LLM_PROVIDERS_JSON).toBe('[{"name":"ds"}]');
    expect(env.LLM_PROVIDER).toBe('ds');
    expect(env.QQ_API_BASE).toBe('https://sandbox.api.sgroup.qq.com');
    expect(env.QQ_MAX_SEND_ATTEMPTS).toBe('2');
    expect(env.SESSION_HISTORY_LIMIT).toBe('20');
    expect(env.HUMANLIKE_TYPING_ENABLED).toBe('false');
    expect(env.AUTO_REPLY_RATE_LIMIT_PER_MINUTE).toBe('12');
    expect(env.XIANYU_COOKIE_TTL_HOURS).toBe('6');
    expect(env.DASHBOARD_ENABLED).toBe('true');
    expect(env.DASHBOARD_URL).toBe('https://example.com/dashboard');
    expect(env.DASHBOARD_TIMEOUT_SECONDS).toBe('60');
    expect(env.DASHBOARD_HEADLESS).toBe('false');
    expect(env.REPLY_RULES_PATH).toBe('C:\\custom\\reply-rules.md');
  });
});
