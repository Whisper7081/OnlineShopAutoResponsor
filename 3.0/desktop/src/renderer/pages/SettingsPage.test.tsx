import { fireEvent, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { DEFAULT_APP_CONFIG } from '../../shared/config';
import type { DesktopAPI } from '../../shared/ipc';
import * as settingsApi from '../api/settings';
import Toaster from '../components/Toaster';
import { useToastStore } from '../stores/toastStore';
import SettingsPage, { BLUR_LOCK_MS } from './SettingsPage';

vi.mock('../api/settings');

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
        data: { hasPassword: true, lockedUntil: null, retryAfterSeconds: 0 },
      })),
      setup: vi.fn(async () => ({
        ok: true as const,
        data: { token: 'tok-setup', expiresAt: Date.now() + 300_000 },
      })),
      verify: vi.fn(async () => ({
        ok: true as const,
        data: { token: 'tok-verify', expiresAt: Date.now() + 300_000 },
      })),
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
          },
        },
      })),
      testQq: vi.fn(async () => ({
        ok: true as const,
        data: { connected: true, message: '连接正常' },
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
      <SettingsPage />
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
  });

  afterEach(() => {
    delete window.desktopAPI;
    vi.restoreAllMocks();
  });

  it('首次未设密码时校验长度与二次确认，通过后进入设置页', async () => {
    vi.mocked(api.auth.getStatus).mockResolvedValue({
      ok: true,
      data: { hasPassword: false, lockedUntil: null, retryAfterSeconds: 0 },
    });
    renderSettings();

    expect(await screen.findByText('首次使用：设置管理密码')).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText('设置管理密码（≥ 6 位）'), '12345');
    await userEvent.type(screen.getByLabelText('确认管理密码'), '12345');
    await userEvent.click(screen.getByRole('button', { name: '保存密码并进入设置' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('密码长度不能少于 6 位');

    await userEvent.clear(screen.getByLabelText('设置管理密码（≥ 6 位）'));
    await userEvent.clear(screen.getByLabelText('确认管理密码'));
    await userEvent.type(screen.getByLabelText('设置管理密码（≥ 6 位）'), 'abc12345');
    await userEvent.type(screen.getByLabelText('确认管理密码'), 'abc12345');
    await userEvent.click(screen.getByRole('button', { name: '保存密码并进入设置' }));

    expect(await screen.findByText('系统设置')).toBeInTheDocument();
    expect(api.config.read).toHaveBeenCalledWith('tok-setup');
  });

  it('区分密码错误与锁定倒计时提示', async () => {
    vi.mocked(api.auth.verify)
      .mockResolvedValueOnce({ ok: false, code: 'invalid_password' })
      .mockResolvedValueOnce({ ok: false, code: 'locked', retryAfterSeconds: 240 });
    renderSettings();

    const input = await screen.findByLabelText('管理密码');
    await userEvent.type(input, 'wrong1');
    await userEvent.click(screen.getByRole('button', { name: '进入设置' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('密码错误');

    await userEvent.type(input, 'wrong2');
    await userEvent.click(screen.getByRole('button', { name: '进入设置' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('已锁定，请 240 秒后重试');
  });

  it('保存配置需二次确认，成功后刷新密钥状态并清空密钥输入框', async () => {
    renderSettings();
    await userEvent.type(await screen.findByLabelText('管理密码'), 'secret123');
    await userEvent.click(screen.getByRole('button', { name: '进入设置' }));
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
    await userEvent.click(screen.getByRole('button', { name: '进入设置' }));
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
    await userEvent.click(screen.getByRole('button', { name: '进入设置' }));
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
    await userEvent.click(screen.getByRole('button', { name: '进入设置' }));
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

  it('失焦超过 10 分钟或卸载页面时注销 token 回到密码门', async () => {
    let now = 10_000_000;
    vi.spyOn(Date, 'now').mockImplementation(() => now);
    const { unmount } = renderSettings();

    await userEvent.type(await screen.findByLabelText('管理密码'), 'secret123');
    await userEvent.click(screen.getByRole('button', { name: '进入设置' }));
    await screen.findByText('系统设置');

    fireEvent.blur(window);
    now += BLUR_LOCK_MS + 1000;
    fireEvent.focus(window);

    expect(await screen.findByText('验证管理密码')).toBeInTheDocument();
    expect(api.auth.logout).toHaveBeenCalledWith('tok-verify');
    unmount();
  });

  it('企业微信 Bot 配置页展示边界提示并加密提交四项敏感凭据后清空输入', async () => {
    renderSettings();
    await userEvent.type(await screen.findByLabelText('管理密码'), 'secret123');
    await userEvent.click(screen.getByRole('button', { name: '进入设置' }));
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
});
