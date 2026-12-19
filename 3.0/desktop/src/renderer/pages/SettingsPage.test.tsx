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
            wechatBridgeTokenConfigured: false,
            wechatNotifyTargetsConfigured: false,
            wechatAdminUserIdsConfigured: false,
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
    wechat: {
      openLogin: vi.fn(async () => ({ ok: true as const, data: null })),
      bridgeStatus: vi.fn(async () => ({
        ok: true as const,
        data: {
          phase: 'stopped' as const,
          managed: false,
          port: null,
          message: '个人微信桥接未启动',
          updatedAt: '2026-12-20T00:00:00.000Z',
        },
      })),
      startBridge: vi.fn(async () => ({
        ok: true as const,
        data: {
          phase: 'running' as const,
          managed: true,
          port: 8787,
          message: '个人微信桥接已启动，等待扫码登录或就绪',
          updatedAt: '2026-12-20T00:00:00.000Z',
        },
      })),
      stopBridge: vi.fn(async () => ({
        ok: true as const,
        data: {
          phase: 'stopped' as const,
          managed: false,
          port: 8787,
          message: '个人微信桥接已停止',
          updatedAt: '2026-12-20T00:00:00.000Z',
        },
      })),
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
          wechatBridgeTokenConfigured: true,
          wechatNotifyTargetsConfigured: true,
          wechatAdminUserIdsConfigured: true,
        },
      },
    }));
    renderSettings();
    await userEvent.type(await screen.findByLabelText('管理密码'), 'secret123');
    await userEvent.click(screen.getByRole('button', { name: '进入设置' }));
    await screen.findByText('系统设置');

    await userEvent.click(screen.getByRole('tab', { name: '个人微信配置' }));
    expect(await screen.findByText(/个人微信号 \/ 个人微信群由独立 Wechaty 桥接进程连接/)).toBeInTheDocument();
    expect(screen.getByText(/二维码只在系统浏览器的本机桥接页面显示/)).toBeInTheDocument();

    await userEvent.type(screen.getByLabelText(/桥接地址（WECHAT_BRIDGE_URL）/), 'http://127.0.0.1:8787');
    const tokenInput = screen.getByLabelText(/桥接口令（WECHAT_BRIDGE_TOKEN/);
    const targetsInput = screen.getByLabelText(/发送白名单 \/ 允许的会话/);
    const adminInput = screen.getByLabelText(/指令管理员（WECHAT_ADMIN_USER_IDS/);
    await userEvent.type(tokenInput, 'bridge-token-test');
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
        wechatBridgeUrl: 'http://127.0.0.1:8787',
        wechatNotifyTextLimit: 1500,
      }),
    );
    expect(savePayload.config).not.toHaveProperty('wechatNotifyTargets');
    expect(savePayload.config).not.toHaveProperty('wechatAdminUserIds');
    expect(savePayload.config).not.toHaveProperty('wechatBridgeToken');
    expect(savePayload.secrets).toEqual(
      expect.objectContaining({
        wechatBridgeToken: 'bridge-token-test',
        wechatNotifyTargets: 'room:ops-test,contact:owner-test',
        wechatAdminUserIds: 'sender-test-1',
      }),
    );

    expect(tokenInput).toHaveValue('');
    expect(targetsInput).toHaveValue('');
    expect(adminInput).toHaveValue('');
    expect(await screen.findByText(/桥接口令（WECHAT_BRIDGE_TOKEN，状态：已配置）/)).toBeInTheDocument();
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
    await userEvent.click(screen.getByRole('button', { name: '刷新桥接状态' }));
    expect(await screen.findByText(/后端当前状态：已启用 · 发送白名单 2 个/)).toBeInTheDocument();
    expect(screen.getByText(/登录 已登录 · 发送就绪 是/)).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: '打开扫码登录页' }));
    expect(api.wechat.openLogin).toHaveBeenCalledWith('tok-verify');
    expect(await screen.findByText('已在本机浏览器打开个人微信扫码登录页')).toBeInTheDocument();
  });

  it('个人微信控制面板可启动、停止桥接并确认退出登录', async () => {
    let loggedIn = true;
    vi.mocked(api.config.read).mockResolvedValue({
      ok: true as const,
      data: {
        config: { ...DEFAULT_APP_CONFIG, wechatBridgeUrl: 'http://127.0.0.1:8787' },
        secrets: {
          llmApiKeyConfigured: false,
          qqBotSecretConfigured: false,
          wecomBotSecretConfigured: false,
          wecomWebhookUrlConfigured: false,
          wecomCallbackTokenConfigured: false,
          wecomCallbackEncodingAesKeyConfigured: false,
          wechatBridgeTokenConfigured: true,
          wechatNotifyTargetsConfigured: true,
          wechatAdminUserIdsConfigured: true,
        },
      },
    });
    vi.mocked(settingsApi.getWechatStatus).mockImplementation(async () => ({
      configured: true,
      notify_target_count: 2,
      logged_in: loggedIn,
      ready: loggedIn,
      last_error: null,
      commands_ready: true,
      admin_count: 1,
    }));
    vi.mocked(settingsApi.logoutWechat).mockImplementation(async () => {
      loggedIn = false;
      return { ok: true };
    });
    renderSettings();
    await userEvent.type(await screen.findByLabelText('管理密码'), 'secret123');
    await userEvent.click(screen.getByRole('button', { name: '进入设置' }));
    await screen.findByText('系统设置');
    await userEvent.click(screen.getByRole('tab', { name: '个人微信配置' }));
    expect(await screen.findByText(/发送白名单 2 个/)).toBeInTheDocument();

    const startButton = screen.getByRole('button', { name: '启动桥接' });
    expect(startButton).toBeEnabled();
    await userEvent.click(startButton);
    expect(api.wechat.startBridge).toHaveBeenCalledWith('tok-verify');
    expect(
      await screen.findByText(/桌面托管进程：运行中 · 端口 8787 · 由桌面管理/),
    ).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: '停止桥接' }));
    expect(api.wechat.stopBridge).toHaveBeenCalledWith('tok-verify');
    expect(await screen.findByText(/桌面托管进程：未启动 · 端口 8787/)).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: '退出登录' }));
    expect(screen.getByText('退出个人微信登录？')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: '确认退出登录' }));
    expect(settingsApi.logoutWechat).toHaveBeenCalledTimes(1);
    expect(await screen.findByText(/登录 未登录/)).toBeInTheDocument();
    expect(await screen.findByText('已退出个人微信登录')).toBeInTheDocument();
  });
});
