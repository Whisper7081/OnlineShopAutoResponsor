import { mkdtempSync, readFileSync, rmSync } from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import {
  ConfigStore,
  ConfigValidationError,
  StorageCorruptError,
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
      wechatNotifyTargetsConfigured: false,
      wechatAdminUserIdsConfigured: false,
      embeddingApiKeyConfigured: false,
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
    expect(() => store.save({ config: { dailySummaryAt: '25:99' } })).toThrow(
      ConfigValidationError,
    );
    expect(() => store.save({ config: { maxReplyChars: 5 } })).toThrow(ConfigValidationError);
    expect(() => store.save({ config: { qqMaxSendAttempts: 5 } })).toThrow(ConfigValidationError);
    expect(() => store.save({ config: { llmExtraBody: 'not-json' } })).toThrow(
      ConfigValidationError,
    );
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
        replyReportWindowSeconds: 0,
        wechatNlEnabled: false,
        wechatNlConfirmTtlSeconds: 300,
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
    expect(env.REPLY_REPORT_WINDOW_SECONDS).toBe('0');
    expect(env.WECHAT_NL_ENABLED).toBe('false');
    expect(env.WECHAT_NL_CONFIRM_TTL_SECONDS).toBe('300');
    expect(env.XIANYU_COOKIE_TTL_HOURS).toBe('6');
    expect(env.DASHBOARD_ENABLED).toBe('true');
    expect(env.DASHBOARD_URL).toBe('https://example.com/dashboard');
    expect(env.DASHBOARD_TIMEOUT_SECONDS).toBe('60');
    expect(env.DASHBOARD_HEADLESS).toBe('false');
    expect(env.REPLY_RULES_PATH).toBe('C:\\custom\\reply-rules.md');
  });

  it('Agent 扩展配置、Embedding 密钥与 MCP 鉴权头加密保存并注入环境变量', () => {
    const store = new ConfigStore(tempDir, createFakeCipher());
    const mcpServersJson = JSON.stringify([
      {
        name: 'lookup',
        transport: 'http',
        url: 'https://mcp.example.test/rpc',
        auth_header_env: 'MCP_LOOKUP_AUTH',
      },
    ]);
    const agentPersonasJson = JSON.stringify([
      {
        persona_id: 'wholesale',
        name: '批发顾问',
        umo_prefixes: ['xianyu_default:buyer:'],
        prompt_appendix: '先确认数量与交期。',
      },
    ]);

    const snapshot = store.save({
      config: {
        agentToolCallingEnabled: true,
        agentToolMaxSteps: 8,
        mcpServersJson,
        agentPersonasJson,
        embeddingBaseUrl: 'https://embed.example.test/v1',
        embeddingModel: 'embed-small',
        humanlikeSplitReplyEnabled: true,
        visionUnderstandingEnabled: true,
      },
      secrets: {
        embeddingApiKey: 'emb-secret-value',
        mcpAuthHeaders: { MCP_LOOKUP_AUTH: 'Bearer header-secret-value' },
      },
    });

    expect(snapshot.config.agentToolCallingEnabled).toBe(true);
    expect(snapshot.config.agentToolMaxSteps).toBe(8);
    expect(snapshot.secrets.embeddingApiKeyConfigured).toBe(true);
    expect(snapshot.secrets.mcpAuthHeadersConfigured).toEqual({ MCP_LOOKUP_AUTH: true });
    expect(JSON.stringify(snapshot)).not.toContain('emb-secret-value');
    expect(JSON.stringify(snapshot)).not.toContain('header-secret-value');

    const rawConfig = readFileSync(path.join(tempDir, 'config.json'), 'utf8');
    expect(rawConfig).not.toContain('emb-secret-value');
    expect(rawConfig).not.toContain('header-secret-value');

    const env = store.toBackendEnv();
    expect(env.AGENT_TOOL_CALLING_ENABLED).toBe('true');
    expect(env.AGENT_TOOL_MAX_STEPS).toBe('8');
    expect(env.MCP_SERVERS_JSON).toBe(mcpServersJson);
    expect(env.AGENT_PERSONAS_JSON).toBe(agentPersonasJson);
    expect(env.EMBEDDING_BASE_URL).toBe('https://embed.example.test/v1');
    expect(env.EMBEDDING_MODEL).toBe('embed-small');
    expect(env.EMBEDDING_API_KEY).toBe('emb-secret-value');
    expect(env.HUMANLIKE_SPLIT_REPLY_ENABLED).toBe('true');
    expect(env.VISION_UNDERSTANDING_ENABLED).toBe('true');
    expect(env.MCP_LOOKUP_AUTH).toBe('Bearer header-secret-value');

    // 加密密钥留空保存时保留既有值
    const next = store.save({
      config: {},
      secrets: { embeddingApiKey: '', mcpAuthHeaders: { MCP_LOOKUP_AUTH: '' } },
    });
    expect(next.secrets.embeddingApiKeyConfigured).toBe(true);
    expect(store.toBackendEnv().EMBEDDING_API_KEY).toBe('emb-secret-value');
  });

  it('Agent 扩展字段默认关闭并严格校验 JSON 数组、步数范围与 MCP 鉴权头声明', () => {
    const store = new ConfigStore(tempDir, createFakeCipher());
    const defaults = store.readSnapshot().config;
    expect(defaults.agentToolCallingEnabled).toBe(false);
    expect(defaults.agentToolMaxSteps).toBe(4);
    expect(defaults.mcpServersJson).toBe('');
    expect(defaults.agentPersonasJson).toBe('');
    expect(defaults.embeddingBaseUrl).toBe('');
    expect(defaults.embeddingModel).toBe('');
    expect(defaults.humanlikeSplitReplyEnabled).toBe(false);
    expect(defaults.visionUnderstandingEnabled).toBe(false);
    expect(store.toBackendEnv().MCP_SERVERS_JSON).toBe('');
    expect(store.toBackendEnv().EMBEDDING_API_KEY).toBeUndefined();

    for (const key of ['mcpServersJson', 'agentPersonasJson'] as const) {
      expect(() => store.save({ config: { [key]: '{}' } })).toThrow(ConfigValidationError);
      expect(() => store.save({ config: { [key]: '[broken' } })).toThrow(ConfigValidationError);
      expect(() => store.save({ config: { [key]: 'x'.repeat(32769) } })).toThrow(
        ConfigValidationError,
      );
    }
    expect(() => store.save({ config: { agentToolMaxSteps: 0 } })).toThrow(ConfigValidationError);
    expect(() => store.save({ config: { agentToolMaxSteps: 13 } })).toThrow(
      ConfigValidationError,
    );
    expect(() => store.save({ config: { agentToolMaxSteps: 2.5 } })).toThrow(
      ConfigValidationError,
    );

    const mcpServersJson = JSON.stringify([
      {
        name: 'lookup',
        transport: 'http',
        url: 'https://mcp.example.test/rpc',
        auth_header_env: 'MCP_LOOKUP_AUTH',
      },
    ]);
    expect(() =>
      store.save({
        config: { mcpServersJson },
        secrets: { mcpAuthHeaders: { OTHER_AUTH: 'Bearer hidden' } },
      }),
    ).toThrow(ConfigValidationError);
    expect(() =>
      store.save({
        config: { mcpServersJson },
        secrets: { mcpAuthHeaders: { 'bad-name': 'Bearer hidden' } },
      }),
    ).toThrow(ConfigValidationError);
  });

  it('身份验证的找回信息、受信任设备与锁定状态只保存在加密存储中并可跨实例读取', () => {
    const store = new ConfigStore(tempDir, createFakeCipher());
    store.save({ config: { llmModel: 'deepseek-flash' } });
    store.setAdminPasswordHash('salt:password-hash');
    store.setAuthRecovery('我的第一只宠物叫什么？', 'salt:answer-hash');
    store.setTrustedDevice(true);
    store.setAuthLockout({ failedAttempts: 1, lockoutCount: 2, lockedUntil: 1_234_567 });

    const reopened = new ConfigStore(tempDir, createFakeCipher());
    expect(reopened.getAdminPasswordHash()).toBe('salt:password-hash');
    expect(reopened.getAuthRecovery()).toEqual({
      question: '我的第一只宠物叫什么？',
      answerHash: 'salt:answer-hash',
    });
    expect(reopened.isTrustedDevice()).toBe(true);
    expect(reopened.getAuthLockout()).toEqual({
      failedAttempts: 1,
      lockoutCount: 2,
      lockedUntil: 1_234_567,
    });

    const rawConfig = readFileSync(path.join(tempDir, 'config.json'), 'utf8');
    expect(rawConfig).not.toContain('answer-hash');
    expect(rawConfig).not.toContain('trustedDevice');
    expect(rawConfig).not.toContain('authLockout');
    expect(rawConfig).not.toContain('password-hash');

    reopened.setTrustedDevice(false);
    reopened.setAuthLockout(null);
    reopened.setAuthRecovery('新问题', 'salt:new-answer-hash');
    const after = new ConfigStore(tempDir, createFakeCipher());
    expect(after.isTrustedDevice()).toBe(false);
    expect(after.getAuthLockout()).toBeNull();
    expect(after.getAuthRecovery()).toEqual({
      question: '新问题',
      answerHash: 'salt:new-answer-hash',
    });
  });

  it('获取供应商模型时优先使用对应独立 API Key，否则回退单供应商 LLM_API_KEY', () => {
    const store = new ConfigStore(tempDir, createFakeCipher());
    const providersJson = JSON.stringify([
      { name: 'deepseek', base_url: 'https://a.test/v1', model: 'm1', api_key_env: 'DS_KEY' },
    ]);
    store.save({
      config: { llmProvidersJson: providersJson },
      secrets: {
        llmApiKey: 'single-fallback-key',
        llmProviderKeys: { DS_KEY: 'provider-specific-key' },
      },
    });

    expect(store.getProviderApiKey('DS_KEY')).toBe('provider-specific-key');
    expect(store.getProviderApiKey('OTHER_KEY')).toBe('single-fallback-key');
    expect(store.getProviderApiKey('')).toBe('single-fallback-key');
    expect(store.getProviderApiKey('  DS_KEY  ')).toBe('provider-specific-key');
  });

  it('secrets.bin 无法解密或损坏时抛出 StorageCorruptError，不伪装成未设置密码', () => {
    const store = new ConfigStore(tempDir, createFakeCipher());
    store.save({ config: {}, secrets: { llmApiKey: 'sk-keep' } });
    const broken = new ConfigStore(tempDir, {
      ...createFakeCipher(),
      decryptString: () => {
        throw new Error('DPAPI decrypt failed');
      },
    });
    expect(() => broken.getAdminPasswordHash()).toThrow(StorageCorruptError);
    expect(() => broken.toBackendEnv()).toThrow(StorageCorruptError);
    expect(() => broken.save({ config: {}, secrets: { llmApiKey: 'sk-new' } })).toThrow(
      StorageCorruptError,
    );
  });

  it('已保存密钥只允许绑定已保存的 base_url，换主机必须提供草稿 Key', () => {
    const store = new ConfigStore(tempDir, createFakeCipher());
    const providersJson = JSON.stringify([
      { name: 'deepseek', base_url: 'https://api.deepseek.com/v1', model: 'm1', api_key_env: 'DS_KEY' },
    ]);
    store.save({
      config: { llmProvidersJson: providersJson },
      secrets: { llmApiKey: 'single-key', llmProviderKeys: { DS_KEY: 'provider-key' } },
    });
    expect(store.hasProviderKeyFor('DS_KEY', 'https://api.deepseek.com/v1/')).toBe(true);
    expect(store.hasProviderKeyFor('DS_KEY', 'https://attacker.example/v1')).toBe(false);
    // 单供应商 LLM_API_KEY 也只在 llmBaseUrl 匹配时可复用
    expect(store.hasProviderKeyFor('', 'https://api.deepseek.com/v1')).toBe(true);
    expect(store.hasProviderKeyFor('', 'https://attacker.example/v1')).toBe(false);
  });
});
