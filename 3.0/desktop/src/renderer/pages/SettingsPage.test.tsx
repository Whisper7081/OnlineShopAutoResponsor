import { fireEvent, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { DEFAULT_APP_CONFIG, type AuthStatus } from '../../shared/config';
import type { DesktopAPI } from '../../shared/ipc';
import { AuthProvider } from '../auth/AuthProvider';
import * as settingsApi from '../api/settings';
import Toaster from '../components/Toaster';
import { useToastStore } from '../stores/toastStore';
import SettingsPage from './SettingsPage';

vi.mock('../api/settings');

function authStatus(overrides: Partial<AuthStatus> = {}): AuthStatus {
  return {
    hasPassword: true,
    hasRecovery: true,
    recoveryQuestion: '我的第一只宠物叫什么？',
    lockedUntil: null,
    retryAfterSeconds: 0,
    attemptsRemaining: 3,
    lockoutStage: 0,
    trustedDevice: false,
    ...overrides,
  };
}

function createDesktopMock(): DesktopAPI {
  return {
    backend: {
      getStatus: vi.fn(),
      restart: vi.fn(),
      openLog: vi.fn(),
      onStatusChange: () => () => undefined,
    },
    auth: {
      getStatus: vi.fn(async () => ({
        ok: true as const,
        data: authStatus(),
      })),
      setup: vi.fn(async () => ({
        ok: true as const,
        data: { token: 'tok-setup', expiresAt: null },
      })),
      verify: vi.fn(async () => ({
        ok: true as const,
        data: { token: 'tok-verify', expiresAt: null },
      })),
      autoLogin: vi.fn(async () => ({ ok: false as const, code: 'unauthorized' as const })),
      rememberDevice: vi.fn(async () => ({ ok: true as const, data: null })),
      forgetDevice: vi.fn(async () => ({ ok: true as const, data: null })),
      recover: vi.fn(async () => ({
        ok: true as const,
        data: { token: 'tok-recover', expiresAt: null },
      })),
      setRecovery: vi.fn(async () => ({ ok: true as const, data: null })),
      changePassword: vi.fn(async () => ({ ok: true as const, data: null })),
      logout: vi.fn(async () => ({ ok: true as const, data: null })),
    },
    config: {
      read: vi.fn(async () => ({
        ok: true as const,
        data: {
          config: { ...DEFAULT_APP_CONFIG },
          secrets: {
            llmApiKeyConfigured: false,
            qqBotSecretConfigured: false,
            wecomBotSecretConfigured: false,
            wecomWebhookUrlConfigured: false,
            wecomCallbackTokenConfigured: false,
            wecomCallbackEncodingAesKeyConfigured: false,
            wechatBridgeTokenConfigured: false,
            wechatNotifyTargetsConfigured: false,
            wechatAdminUserIdsConfigured: false,
            embeddingApiKeyConfigured: false,
          },
        },
      })),
      save: vi.fn(async () => ({
        ok: true as const,
        data: {
          config: { ...DEFAULT_APP_CONFIG, llmModel: 'deepseek-chat' },
          secrets: {
            llmApiKeyConfigured: true,
            qqBotSecretConfigured: false,
            wecomBotSecretConfigured: true,
            wecomWebhookUrlConfigured: true,
            wecomCallbackTokenConfigured: true,
            wecomCallbackEncodingAesKeyConfigured: true,
            wechatBridgeTokenConfigured: true,
            wechatNotifyTargetsConfigured: true,
            wechatAdminUserIdsConfigured: true,
            embeddingApiKeyConfigured: true,
          },
        },
      })),
      testQq: vi.fn(async () => ({
        ok: true as const,
        data: { connected: true, message: '连接正常' },
      })),
      fetchProviderModels: vi.fn(async () => ({
        ok: true as const,
        data: { ok: false, models: [], message: '未配置' },
      })),
      setAdapterField: vi.fn(async () => ({
        ok: true as const,
        data: { ok: true, message: '已保存，重启后端后生效', restartRequired: true },
      })),
    },
    xianyu: {
      openLogin: vi.fn(),
    },
  };
}

function renderSettings() {
  return render(
    <>
      <AuthProvider>
        <SettingsPage />
      </AuthProvider>
      <Toaster />
    </>,
  );
}

describe('SettingsPage & PasswordGate', () => {
  let api: DesktopAPI;

  beforeEach(() => {
    useToastStore.setState({ toasts: [] });
    api = createDesktopMock();
    window.desktopAPI = api;
    vi.mocked(settingsApi.getLlmProviders).mockResolvedValue({ active: 'default', providers: [] });
    vi.mocked(settingsApi.getQqStatus).mockResolvedValue({
      configured: false,
      admin_count: 0,
      ws_enabled: false,
      ws_connected: false,
      last_ws_event_at: null,
      last_ws_error: null,
    });
    vi.mocked(settingsApi.getWecomStatus).mockResolvedValue({
      configured: false,
      bot_configured: false,
      webhook_configured: false,
      callback_configured: false,
      target_chat_configured: false,
      admin_count: 0,
      commands_ready: false,
      ws_enabled: true,
      ws_connected: false,
      last_ws_event_at: null,
      last_ws_error: null,
      notify_transport: 'auto',
      transport: 'disabled',
    });
    vi.mocked(settingsApi.getWechatStatus).mockResolvedValue({
      configured: false,
      notify_target_count: 0,
      logged_in: false,
      ready: false,
      last_error: null,
      commands_ready: false,
      admin_count: 0,
    });
  });

  afterEach(() => {
    delete window.desktopAPI;
    vi.restoreAllMocks();
  });

  it('首次未设密码时校验长度与二次确认，通过后进入设置页', async () => {
    vi.mocked(api.auth.getStatus).mockResolvedValue({
      ok: true,
      data: authStatus({
        hasPassword: false,
        hasRecovery: false,
        recoveryQuestion: null,
      }),
    });
    renderSettings();

    expect(await screen.findByText('首次使用，先设置管理密码')).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText('设置管理密码（≥ 6 位）'), '12345');
    await userEvent.type(screen.getByLabelText('确认管理密码'), '12345');
    await userEvent.click(screen.getByRole('button', { name: '保存密码并进入' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('密码长度不能少于 6 位');

    await userEvent.clear(screen.getByLabelText('设置管理密码（≥ 6 位）'));
    await userEvent.clear(screen.getByLabelText('确认管理密码'));
    await userEvent.type(screen.getByLabelText('设置管理密码（≥ 6 位）'), 'abc12345');
    await userEvent.type(screen.getByLabelText('确认管理密码'), 'abc12345');
    await userEvent.type(screen.getByLabelText(/找回密码问题/), '我的第一只宠物叫什么？');
    await userEvent.type(screen.getByLabelText('找回答案'), 'Milo');
    await userEvent.type(screen.getByLabelText('确认找回答案'), 'Milo');
    await userEvent.click(screen.getByRole('button', { name: '保存密码并进入' }));

    expect(await screen.findByText('系统设置')).toBeInTheDocument();
    expect(api.auth.setup).toHaveBeenCalledWith(
      'abc12345',
      '我的第一只宠物叫什么？',
      'Milo',
    );
    expect(api.config.read).toHaveBeenCalledWith('tok-setup');
  });

  it('区分密码错误与锁定倒计时提示', async () => {
    vi.mocked(api.auth.verify)
      .mockResolvedValueOnce({ ok: false, code: 'invalid_password' })
      .mockResolvedValueOnce({ ok: false, code: 'locked', retryAfterSeconds: 240 });
    renderSettings();

    const input = await screen.findByLabelText('管理密码');
    await userEvent.type(input, 'wrong1');
    await userEvent.click(screen.getByRole('button', { name: '进入' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('密码错误');

    await userEvent.type(input, 'wrong2');
    await userEvent.click(screen.getByRole('button', { name: '进入' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('已锁定');
    expect(await screen.findByRole('alert')).toHaveTextContent('04:00');
  });

  it('保存配置需二次确认，成功后刷新密钥状态并清空密钥输入框', async () => {
    renderSettings();
    await userEvent.type(await screen.findByLabelText('管理密码'), 'secret123');
    await userEvent.click(screen.getByRole('button', { name: '进入' }));
    expect(await screen.findByText('系统设置')).toBeInTheDocument();

    const keyInput = screen.getByLabelText(/LLM API Key/);
    await userEvent.type(keyInput, 'sk-live-key');
    await userEvent.click(screen.getByRole('button', { name: '保存配置' }));
    expect(api.config.save).not.toHaveBeenCalled();

    const dialog = screen.getByRole('dialog');
    await userEvent.click(within(dialog).getByRole('button', { name: '确认保存' }));

    expect(api.config.save).toHaveBeenCalledWith(
      'tok-verify',
      expect.objectContaining({
        secrets: expect.objectContaining({ llmApiKey: 'sk-live-key' }),
      }),
    );
    expect(await screen.findByText(/LLM API Key（状态：已配置）/)).toBeInTheDocument();
    expect(keyInput).toHaveValue('');
  });

  it('QQ 配置页支持主进程直连测试连接，通用页频率上限可填写并保存', async () => {
    renderSettings();
    await userEvent.type(await screen.findByLabelText('管理密码'), 'secret123');
    await userEvent.click(screen.getByRole('button', { name: '进入' }));
    await screen.findByText('系统设置');

    await userEvent.click(screen.getByRole('tab', { name: 'QQ Bot 配置' }));
    await userEvent.click(screen.getByRole('button', { name: '测试连接' }));
    expect(api.config.testQq).toHaveBeenCalledWith('tok-verify', expect.any(Object));
    expect((await screen.findAllByText('连接正常')).length).toBeGreaterThan(0);

    await userEvent.click(screen.getByRole('tab', { name: '通用配置' }));
    const rateInput = screen.getByLabelText(/自动回复频率上限/);
    expect(rateInput).toBeEnabled();
    await userEvent.clear(rateInput);
    await userEvent.type(rateInput, '10');
    await userEvent.click(screen.getByRole('button', { name: '保存配置' }));
    const dialog = screen.getByRole('dialog');
    await userEvent.click(within(dialog).getByRole('button', { name: '确认保存' }));
    expect(api.config.save).toHaveBeenCalledWith(
      'tok-verify',
      expect.objectContaining({
        config: expect.objectContaining({ autoReplyRateLimitPerMinute: 10 }),
      }),
    );
  });

  it('保存并重启后端在确认后依次保存并触发重启', async () => {
    vi.mocked(api.backend.restart).mockResolvedValue({
      ok: true,
      data: {
        phase: 'ready',
        mode: 'managed',
        port: 10086,
        message: '本地服务已就绪',
        exitCode: null,
        updatedAt: '2026-12-14T10:00:00Z',
      },
    });
    renderSettings();
    await userEvent.type(await screen.findByLabelText('管理密码'), 'secret123');
    await userEvent.click(screen.getByRole('button', { name: '进入' }));
    await screen.findByText('系统设置');

    await userEvent.click(screen.getByRole('button', { name: '保存并重启后端' }));
    await userEvent.click(
      within(screen.getByRole('dialog')).getByRole('button', { name: '确认保存并重启' }),
    );
    expect(api.config.save).toHaveBeenCalledTimes(1);
    expect(api.backend.restart).toHaveBeenCalledTimes(1);
    expect(await screen.findByText('配置已保存，本地服务已重启生效')).toBeInTheDocument();
  });

  it('多供应商配置声明 api_key_env 后按供应商分别填写密钥并提交加密保存', async () => {
    renderSettings();
    await userEvent.type(await screen.findByLabelText('管理密码'), 'secret123');
    await userEvent.click(screen.getByRole('button', { name: '进入' }));
    await screen.findByText('系统设置');

    const json = screen.getByLabelText(/多供应商配置 JSON 数组/);
    fireEvent.change(json, {
      target: {
        value:
          '[{"name":"deepseek","base_url":"https://a.test/v1","model":"m1","api_key_env":"DS_KEY"}]',
      },
    });

    const providerKeyInput = await screen.findByLabelText(/DS_KEY/);
    await userEvent.type(providerKeyInput, 'sk-ds-9');
    await userEvent.click(screen.getByRole('button', { name: '保存配置' }));
    await userEvent.click(
      within(screen.getByRole('dialog')).getByRole('button', { name: '确认保存' }),
    );

    expect(api.config.save).toHaveBeenCalledWith(
      'tok-verify',
      expect.objectContaining({
        secrets: expect.objectContaining({ llmProviderKeys: { DS_KEY: 'sk-ds-9' } }),
      }),
    );
  });

  it('验证通过后本次运行持续有效，失焦与离开设置页都不会重新要求验证', async () => {
    const { unmount } = renderSettings();

    await userEvent.type(await screen.findByLabelText('管理密码'), 'secret123');
    await userEvent.click(screen.getByRole('button', { name: '进入' }));
    await screen.findByText('系统设置');

    fireEvent.blur(window);
    fireEvent.focus(window);

    expect(screen.getByText('系统设置')).toBeInTheDocument();
    expect(screen.queryByLabelText('管理密码')).not.toBeInTheDocument();
    expect(api.auth.verify).toHaveBeenCalledTimes(1);
    unmount();
    expect(api.auth.logout).not.toHaveBeenCalled();
  });

  it('点击立即锁定会注销会话并回到身份验证页', async () => {
    renderSettings();
    await userEvent.type(await screen.findByLabelText('管理密码'), 'secret123');
    await userEvent.click(screen.getByRole('button', { name: '进入' }));
    await screen.findByText('系统设置');

    await userEvent.click(screen.getByRole('button', { name: '立即锁定' }));
    expect(api.auth.logout).toHaveBeenCalledWith('tok-verify');
    expect(await screen.findByRole('heading', { name: '欢迎回来' })).toBeInTheDocument();
    expect(screen.queryByText('系统设置')).not.toBeInTheDocument();
  });

  it('安全页可设置找回问题、保存答案并管理受信任设备', async () => {
    renderSettings();
    await userEvent.type(await screen.findByLabelText('管理密码'), 'secret123');
    await userEvent.click(screen.getByRole('button', { name: '进入' }));
    await screen.findByText('系统设置');

    await userEvent.click(screen.getByRole('tab', { name: '安全' }));
    expect(screen.getByText('受信任设备')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: '记住此设备' }));
    expect(api.auth.rememberDevice).toHaveBeenCalledWith('tok-verify');

    const questionInput = screen.getByLabelText('找回密码的问题');
    await userEvent.clear(questionInput);
    await userEvent.type(questionInput, '我最喜欢的城市？');
    await userEvent.type(screen.getByLabelText(/找回答案/), '杭州');
    await userEvent.click(screen.getByRole('button', { name: '保存找回问题' }));

    expect(api.auth.setRecovery).toHaveBeenCalledWith(
      'tok-verify',
      '我最喜欢的城市？',
      '杭州',
    );
  });

  it('LLM 供应商卡片可经主进程获取模型并用返回列表回填', async () => {
    vi.mocked(api.config.read).mockResolvedValue({
      ok: true as const,
      data: {
        config: {
          ...DEFAULT_APP_CONFIG,
          llmProvidersJson: JSON.stringify([
            {
              name: 'deepseek',
              base_url: 'https://api.deepseek.com/v1',
              model: 'deepseek-chat',
              priority: 1,
              api_key_env: 'DS_KEY',
            },
          ]),
        },
        secrets: {
          llmApiKeyConfigured: false,
          qqBotSecretConfigured: false,
          wecomBotSecretConfigured: false,
          wecomWebhookUrlConfigured: false,
          wecomCallbackTokenConfigured: false,
          wecomCallbackEncodingAesKeyConfigured: false,
          wechatNotifyTargetsConfigured: false,
          wechatAdminUserIdsConfigured: false,
          embeddingApiKeyConfigured: false,
          llmProviderKeysConfigured: { DS_KEY: true },
        },
      },
    });
    vi.mocked(api.config.fetchProviderModels).mockResolvedValue({
      ok: true as const,
      data: {
        ok: true,
        models: ['deepseek-chat', 'deepseek-reasoner'],
        message: '已获取 2 个模型',
      },
    });

    renderSettings();
    await userEvent.type(await screen.findByLabelText('管理密码'), 'secret123');
    await userEvent.click(screen.getByRole('button', { name: '进入' }));
    await screen.findByText('系统设置');

    const card = await screen.findByRole('region', { name: '供应商 deepseek' });
    await userEvent.click(within(card).getByRole('button', { name: '获取模型' }));
    expect(api.config.fetchProviderModels).toHaveBeenCalledWith('tok-verify', {
      baseUrl: 'https://api.deepseek.com/v1',
      apiKeyEnv: 'DS_KEY',
    });
    const select = await within(card).findByLabelText('选择 deepseek 的模型');
    await userEvent.selectOptions(select, 'deepseek-reasoner');
    expect(select).toHaveValue('deepseek-reasoner');
  });

  it('Agent 与扩展页提交能力开关、Embedding 密钥及 MCP 鉴权头，保存后清空密钥输入', async () => {
    vi.mocked(api.config.save).mockImplementation(async (_token, payload) => ({
      ok: true as const,
      data: {
        config: { ...DEFAULT_APP_CONFIG, ...payload.config },
        secrets: {
          llmApiKeyConfigured: false,
          qqBotSecretConfigured: false,
          wecomBotSecretConfigured: false,
          wecomWebhookUrlConfigured: false,
          wecomCallbackTokenConfigured: false,
          wecomCallbackEncodingAesKeyConfigured: false,
          wechatNotifyTargetsConfigured: false,
          wechatAdminUserIdsConfigured: false,
          embeddingApiKeyConfigured: true,
          mcpAuthHeadersConfigured: { MCP_TEST_AUTH: true },
        },
      },
    }));
    renderSettings();
    await userEvent.type(await screen.findByLabelText('管理密码'), 'secret123');
    await userEvent.click(screen.getByRole('button', { name: '进入' }));
    await screen.findByText('系统设置');

    await userEvent.click(screen.getByRole('tab', { name: 'Agent 与扩展' }));
    expect(await screen.findByText('核心能力开关')).toBeInTheDocument();
    expect(screen.getByText(/所有场景人设仅作为附加段叠加在/)).toBeInTheDocument();

    await userEvent.click(screen.getByLabelText(/启用受控 Tool-Calling Agent/));
    await userEvent.click(screen.getByLabelText(/启用多模态识图/));
    await userEvent.click(screen.getByLabelText(/启用拟人分段回复/));
    const maxSteps = screen.getByLabelText(/Tool-Calling 最大步数/);
    fireEvent.change(maxSteps, { target: { value: '8' } });
    await userEvent.type(screen.getByLabelText(/Embedding Base URL/), 'https://embed.test/v1');
    await userEvent.type(screen.getByLabelText(/Embedding Model/), 'embed-small');
    await userEvent.type(screen.getByLabelText(/Embedding API Key/), 'emb-secret-input');

    await userEvent.click(screen.getByRole('button', { name: '新增 MCP Server' }));
    const mcpCard = await screen.findByRole('region', { name: 'MCP Server mcp-1' });
    await userEvent.type(within(mcpCard).getByLabelText(/HTTP URL/), 'https://mcp.test/rpc');
    await userEvent.type(
      within(mcpCard).getByLabelText(/鉴权头环境变量/),
      'MCP_TEST_AUTH',
    );
    const authInput = await within(mcpCard).findByLabelText(/MCP_TEST_AUTH 鉴权头值/);
    await userEvent.type(authInput, 'Bearer mcp-secret-input');

    await userEvent.click(screen.getByRole('button', { name: '保存配置' }));
    await userEvent.click(
      within(screen.getByRole('dialog')).getByRole('button', { name: '确认保存' }),
    );

    expect(api.config.save).toHaveBeenCalledWith(
      'tok-verify',
      expect.objectContaining({
        config: expect.objectContaining({
          agentToolCallingEnabled: true,
          agentToolMaxSteps: 8,
          visionUnderstandingEnabled: true,
          humanlikeSplitReplyEnabled: true,
          embeddingBaseUrl: 'https://embed.test/v1',
          embeddingModel: 'embed-small',
          mcpServersJson: expect.stringContaining('MCP_TEST_AUTH'),
        }),
        secrets: expect.objectContaining({
          embeddingApiKey: 'emb-secret-input',
          mcpAuthHeaders: { MCP_TEST_AUTH: 'Bearer mcp-secret-input' },
        }),
      }),
    );
    expect(api.config.save).toHaveBeenCalledWith(
      'tok-verify',
      expect.not.objectContaining({
        config: expect.objectContaining({
          mcpServersJson: expect.stringContaining('Bearer mcp-secret-input'),
        }),
      }),
    );
    expect(screen.getByLabelText(/Embedding API Key/)).toHaveValue('');
    expect(await screen.findByLabelText(/MCP_TEST_AUTH 鉴权头值（状态：已配置）/)).toHaveValue(
      '',
    );
  });

  it('企业微信 Bot 配置页展示边界提示并加密提交四项敏感凭据后清空输入', async () => {
    renderSettings();
    await userEvent.type(await screen.findByLabelText('管理密码'), 'secret123');
    await userEvent.click(screen.getByRole('button', { name: '进入' }));
    await screen.findByText('系统设置');

    await userEvent.click(screen.getByRole('tab', { name: '企业微信 Bot 配置' }));
    expect(await screen.findByText(/仅支持企业微信官方能力/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: '测试连接' })).not.toBeInTheDocument();

    await userEvent.type(screen.getByLabelText(/智能机器人 BotID/), 'bot-wecom-1');
    const secretInput = screen.getByLabelText(/智能机器人 Secret/);
    const webhookInput = screen.getByLabelText(/群机器人 Webhook URL/);
    const tokenInput = screen.getByLabelText(/回调 Token/);
    const aesInput = screen.getByLabelText(/EncodingAESKey/);

    await userEvent.type(secretInput, 'wc-sec-1');
    await userEvent.type(webhookInput, 'https://qyapi.weixin.qq.com/hook?key=k1');
    await userEvent.type(tokenInput, 'wc-tok-1');
    await userEvent.type(aesInput, 'wc-aes-1');

    await userEvent.click(screen.getByRole('button', { name: '保存配置' }));
    await userEvent.click(
      within(screen.getByRole('dialog')).getByRole('button', { name: '确认保存' }),
    );

    expect(api.config.save).toHaveBeenCalledWith(
      'tok-verify',
      expect.objectContaining({
        config: expect.objectContaining({ wecomBotId: 'bot-wecom-1' }),
        secrets: expect.objectContaining({
          wecomBotSecret: 'wc-sec-1',
          wecomWebhookUrl: 'https://qyapi.weixin.qq.com/hook?key=k1',
          wecomCallbackToken: 'wc-tok-1',
          wecomCallbackEncodingAesKey: 'wc-aes-1',
        }),
      }),
    );
    expect(secretInput).toHaveValue('');
    expect(webhookInput).toHaveValue('');
    expect(tokenInput).toHaveValue('');
    expect(aesInput).toHaveValue('');
    expect(await screen.findByText(/智能机器人 Secret（WECOM_BOT_SECRET，状态：已配置）/)).toBeInTheDocument();
  });

  it('个人微信配置页将口令、目标与管理员标识作为密钥保存，并支持刷新状态和打开本机扫码页', async () => {
    vi.mocked(api.config.save).mockImplementation(async (_token, payload) => ({
      ok: true as const,
      data: {
        config: { ...DEFAULT_APP_CONFIG, ...payload.config },
        secrets: {
          llmApiKeyConfigured: false,
          qqBotSecretConfigured: false,
          wecomBotSecretConfigured: false,
          wecomWebhookUrlConfigured: false,
          wecomCallbackTokenConfigured: false,
          wecomCallbackEncodingAesKeyConfigured: false,
          wechatNotifyTargetsConfigured: true,
          wechatAdminUserIdsConfigured: true,
          embeddingApiKeyConfigured: true,
        },
      },
    }));
    renderSettings();
    await userEvent.type(await screen.findByLabelText('管理密码'), 'secret123');
    await userEvent.click(screen.getByRole('button', { name: '进入' }));
    await screen.findByText('系统设置');

    await userEvent.click(screen.getByRole('tab', { name: '个人微信配置' }));
    expect(await screen.findByText(/个人微信走本机 4.x 客户端/)).toBeInTheDocument();

    const targetsInput = screen.getByLabelText(/发送白名单 \/ 允许的会话/);
    const adminInput = screen.getByLabelText(/指令管理员（WECHAT_ADMIN_USER_IDS/);
    await userEvent.type(targetsInput, 'room:ops-test,contact:owner-test');
    await userEvent.type(adminInput, 'sender-test-1');

    const limitInput = screen.getByLabelText('通知字数上限（50-4000）');
    fireEvent.change(limitInput, { target: { value: '1500' } });
    await userEvent.click(screen.getByRole('button', { name: '保存配置' }));
    await userEvent.click(
      within(screen.getByRole('dialog')).getByRole('button', { name: '确认保存' }),
    );

    const savePayload = vi.mocked(api.config.save).mock.calls[0][1];
    expect(savePayload.config).toEqual(
      expect.objectContaining({
        wechatNotifyTextLimit: 1500,
      }),
    );
    expect(savePayload.config).not.toHaveProperty('wechatNotifyTargets');
    expect(savePayload.config).not.toHaveProperty('wechatAdminUserIds');
    expect(savePayload.secrets).toEqual(
      expect.objectContaining({
        wechatNotifyTargets: 'room:ops-test,contact:owner-test',
        wechatAdminUserIds: 'sender-test-1',
      }),
    );

    expect(targetsInput).toHaveValue('');
    expect(adminInput).toHaveValue('');
    expect(screen.getByText(/发送白名单 \/ 允许的会话（WECHAT_NOTIFY_TARGETS，状态：已配置）/)).toBeInTheDocument();
    expect(screen.getByText(/指令管理员（WECHAT_ADMIN_USER_IDS，状态：已配置）/)).toBeInTheDocument();

    vi.mocked(settingsApi.getWechatStatus).mockResolvedValueOnce({
      configured: true,
      notify_target_count: 2,
      logged_in: true,
      ready: true,
      last_error: null,
      commands_ready: true,
      admin_count: 1,
    });
    await userEvent.click(screen.getByRole('button', { name: '刷新客户端状态' }));
    expect(await screen.findByText(/后端当前状态：已启用 · 发送白名单 2 个/)).toBeInTheDocument();
    expect(screen.getByText(/登录 已登录 · 发送就绪 是/)).toBeInTheDocument();
  });

});
