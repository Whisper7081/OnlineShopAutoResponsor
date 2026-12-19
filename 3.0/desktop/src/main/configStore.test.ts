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
      wecomBotSecretConfigured: false,
      wecomWebhookUrlConfigured: false,
      wecomCallbackTokenConfigured: false,
      wecomCallbackEncodingAesKeyConfigured: false,
      wechatBridgeTokenConfigured: false,
      wechatNotifyTargetsConfigured: false,
      wechatAdminUserIdsConfigured: false,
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

  it('企业微信配置与敏感密钥加密保存、留空保留并注入 WECOM_* 环境变量', () => {
    const store = new ConfigStore(tempDir, createFakeCipher());
    const snapshot = store.save({
      config: {
        wecomBotId: 'bot-100',
        wecomTargetChatId: 'chat-ops',
        wecomAdminUserIds: 'admin-a,admin-b',
        wecomAllowAllGroupMembers: false,
        wecomWsEnabled: false,
        wecomNotifyTransport: 'webhook',
        wecomCallbackReceiveId: 'recv-1',
        wecomNlEnabled: true,
        wecomChatEnabled: true,
      },
      secrets: {
        wecomBotSecret: 'wecom-secret-val',
        wecomWebhookUrl: 'https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=hook-secret',
        wecomCallbackToken: 'cb-token-secret',
        wecomCallbackEncodingAesKey: 'cb-aes-key-secret',
      },
    });

    expect(snapshot.secrets.wecomBotSecretConfigured).toBe(true);
    expect(snapshot.secrets.wecomWebhookUrlConfigured).toBe(true);
    expect(snapshot.secrets.wecomCallbackTokenConfigured).toBe(true);
    expect(snapshot.secrets.wecomCallbackEncodingAesKeyConfigured).toBe(true);

    const rawConfig = readFileSync(path.join(tempDir, 'config.json'), 'utf8');
    expect(rawConfig).not.toContain('wecom-secret-val');
    expect(rawConfig).not.toContain('hook-secret');
    expect(rawConfig).not.toContain('cb-token-secret');
    expect(rawConfig).not.toContain('cb-aes-key-secret');

    const env = store.toBackendEnv();
    expect(env.WECOM_BOT_ID).toBe('bot-100');
    expect(env.WECOM_BOT_SECRET).toBe('wecom-secret-val');
    expect(env.WECOM_TARGET_CHAT_ID).toBe('chat-ops');
    expect(env.WECOM_ADMIN_USER_IDS).toBe('admin-a,admin-b');
    expect(env.WECOM_ALLOW_ALL_GROUP_MEMBERS).toBe('false');
    expect(env.WECOM_WS_ENABLED).toBe('false');
    expect(env.WECOM_NOTIFY_TRANSPORT).toBe('webhook');
    expect(env.WECOM_WEBHOOK_URL).toContain('hook-secret');
    expect(env.WECOM_CALLBACK_TOKEN).toBe('cb-token-secret');
    expect(env.WECOM_CALLBACK_ENCODING_AES_KEY).toBe('cb-aes-key-secret');
    expect(env.WECOM_CALLBACK_RECEIVE_ID).toBe('recv-1');
    expect(env.WECOM_NL_ENABLED).toBe('true');
    expect(env.WECOM_CHAT_ENABLED).toBe('true');

    // 留空保存不覆盖既有企微密钥
    store.save({
      config: { wecomBotId: 'bot-101' },
      secrets: { wecomBotSecret: '', wecomWebhookUrl: '' },
    });
    const nextEnv = store.toBackendEnv();
    expect(nextEnv.WECOM_BOT_ID).toBe('bot-101');
    expect(nextEnv.WECOM_BOT_SECRET).toBe('wecom-secret-val');
    expect(nextEnv.WECOM_WEBHOOK_URL).toContain('hook-secret');

    expect(() =>
      store.save({
        config: { wecomNotifyTransport: 'invalid' as 'auto' },
      }),
    ).toThrow(ConfigValidationError);
    expect(() =>
      store.save({
        config: { wecomMaxSendAttempts: 4 },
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

  it('个人微信目标与管理员标识只加密保存，并注入 WECHAT_* 环境变量', () => {
    const store = new ConfigStore(tempDir, createFakeCipher());
    const snapshot = store.save({
      config: {
        wechatBridgeUrl: 'http://127.0.0.1:8787',
        wechatAllowAllMembers: false,
        wechatNotifyTextLimit: 1800,
        wechatBridgeTimeoutSeconds: 12,
        wechatBridgeMaxAttempts: 2,
      },
      secrets: {
        wechatBridgeToken: 'bridge-secret-test',
        wechatNotifyTargets: 'room:ops-test,contact:owner-test',
        wechatAdminUserIds: 'sender-test-1',
      },
    });

    expect(snapshot.config.wechatBridgeUrl).toBe('http://127.0.0.1:8787');
    expect(snapshot.config.wechatAllowAllMembers).toBe(false);
    expect(snapshot.secrets).toEqual(
      expect.objectContaining({
        wechatBridgeTokenConfigured: true,
        wechatNotifyTargetsConfigured: true,
        wechatAdminUserIdsConfigured: true,
      }),
    );
    expect(store.getWechatBridgeToken()).toBe('bridge-secret-test');
    const rawConfig = readFileSync(path.join(tempDir, 'config.json'), 'utf8');
    expect(rawConfig).not.toContain('bridge-secret-test');
    expect(rawConfig).not.toContain('ops-test');
    expect(rawConfig).not.toContain('sender-test-1');
    expect(rawConfig).not.toContain('WECHAT_NOTIFY_TARGETS');

    const env = store.toBackendEnv();
    expect(env.WECHAT_BRIDGE_URL).toBe('http://127.0.0.1:8787');
    expect(env.WECHAT_BRIDGE_TOKEN).toBe('bridge-secret-test');
    expect(env.WECHAT_NOTIFY_TARGETS).toBe('room:ops-test,contact:owner-test');
    expect(env.WECHAT_ADMIN_USER_IDS).toBe('sender-test-1');
    expect(env.WECHAT_ALLOW_ALL_MEMBERS).toBe('false');
    expect(env.WECHAT_NOTIFY_TEXT_LIMIT).toBe('1800');
    expect(env.WECHAT_BRIDGE_TIMEOUT_SECONDS).toBe('12');
    expect(env.WECHAT_BRIDGE_MAX_ATTEMPTS).toBe('2');

    store.save({ config: { wechatNotifyTextLimit: 1900 }, secrets: { wechatBridgeToken: '' } });
    const nextSnapshot = store.readSnapshot();
    expect(nextSnapshot.secrets.wechatBridgeTokenConfigured).toBe(true);
    expect(store.toBackendEnv().WECHAT_BRIDGE_TOKEN).toBe('bridge-secret-test');
    expect(store.toBackendEnv().WECHAT_NOTIFY_TEXT_LIMIT).toBe('1900');
  });

  it('拒绝半配置的个人微信桥接、非法目标与非 HTTP(S) 地址', () => {
    const store = new ConfigStore(tempDir, createFakeCipher());
    expect(() => store.save({ config: { wechatBridgeUrl: 'http://127.0.0.1:8787' } })).toThrow(
      ConfigValidationError,
    );
    expect(() =>
      store.save({
        config: { wechatBridgeUrl: 'http://127.0.0.1:8787' },
        secrets: { wechatNotifyTargets: 'ops-test' },
      }),
    ).toThrow(ConfigValidationError);
    expect(() =>
      store.save({
        config: { wechatBridgeUrl: 'http://127.0.0.1:8787' },
        secrets: { wechatNotifyTargets: 'room:' },
      }),
    ).toThrow(ConfigValidationError);
    expect(() =>
      store.save({
        config: { wechatBridgeUrl: 'file:///C:/bridge' },
        secrets: { wechatNotifyTargets: 'room:ops-test' },
      }),
    ).toThrow(ConfigValidationError);
    expect(() =>
      store.save({
        config: { wechatBridgeUrl: 'http://127.0.0.1:8787', wechatBridgeMaxAttempts: 4 },
        secrets: { wechatNotifyTargets: 'room:ops-test' },
      }),
    ).toThrow(ConfigValidationError);
    expect(store.readConfig().wechatBridgeUrl).toBe('');
    expect(store.readSnapshot().secrets.wechatNotifyTargetsConfigured).toBe(false);
  });
});
