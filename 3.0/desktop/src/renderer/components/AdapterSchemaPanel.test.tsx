import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { DEFAULT_APP_CONFIG, type AppConfig, type SecretStatus } from '../../shared/config';
import type { DesktopAPI } from '../../shared/ipc';
import { AuthProvider } from '../auth/AuthProvider';
import { useToastStore } from '../stores/toastStore';
import AdapterSchemaPanel from './AdapterSchemaPanel';

const SECRETS: SecretStatus = {
  llmApiKeyConfigured: false,
  qqBotSecretConfigured: false,
  wecomBotSecretConfigured: false,
  wecomWebhookUrlConfigured: false,
  wecomCallbackTokenConfigured: false,
  wecomCallbackEncodingAesKeyConfigured: false,
  wechatNotifyTargetsConfigured: false,
  wechatAdminUserIdsConfigured: false,
  embeddingApiKeyConfigured: false,
};

function createDesktopAPI(
  config: Partial<AppConfig> = {},
  secrets: Partial<SecretStatus> = {},
  setAdapterField?: DesktopAPI['config']['setAdapterField'],
) {
  const read = vi.fn(async () => ({
    ok: true as const,
    data: {
      config: { ...DEFAULT_APP_CONFIG, ...config },
      secrets: { ...SECRETS, ...secrets },
    },
  }));
  const saveField =
    setAdapterField ??
    vi.fn(async () => ({
      ok: true as const,
      data: { ok: true, message: '已保存，重启后端后生效', restartRequired: true },
    }));
  const api = {
    backend: {
      getStatus: vi.fn(),
      restart: vi.fn(async () => ({
        ok: true as const,
        data: { phase: 'ready' as const, mode: 'managed' as const, port: 10086, message: 'ok', exitCode: null, updatedAt: '' },
      })),
      openLog: vi.fn(),
      onStatusChange: () => () => undefined,
    },
    auth: {
      getStatus: vi.fn(async () => ({
        ok: true as const,
        data: {
          hasPassword: true,
          hasRecovery: true,
          recoveryQuestion: '问题',
          lockedUntil: null,
          retryAfterSeconds: 0,
          attemptsRemaining: 3,
          lockoutStage: 0,
          trustedDevice: true,
        },
      })),
      autoLogin: vi.fn(async () => ({
        ok: true as const,
        data: { token: 'tok', expiresAt: null },
      })),
      setup: vi.fn(),
      verify: vi.fn(),
      rememberDevice: vi.fn(async () => ({ ok: true as const, data: null })),
      forgetDevice: vi.fn(async () => ({ ok: true as const, data: null })),
      recover: vi.fn(),
      setRecovery: vi.fn(),
      changePassword: vi.fn(),
      logout: vi.fn(async () => ({ ok: true as const, data: null })),
    },
    config: {
      read,
      save: vi.fn(),
      testQq: vi.fn(),
      fetchProviderModels: vi.fn(),
      setAdapterField: saveField,
    },
    xianyu: { openLogin: vi.fn() },
  } as unknown as DesktopAPI;
  return { api, read, saveField };
}

function mockFetch(schemas: Record<string, unknown[]>) {
  return vi.spyOn(globalThis, 'fetch').mockImplementation((input, init) => {
    const url = String(input);
    if (url === '/api/adapters' && init?.method === 'GET') {
      return Promise.resolve(
        new Response(
          JSON.stringify({
            count: 2,
            adapters: [
              {
                instance_id: 'xianyu_default',
                channel: 'xianyu',
                running: true,
                healthy: true,
                detail: 'backend=mock',
              },
              {
                instance_id: 'qq_default',
                channel: 'qq',
                running: false,
                healthy: false,
                detail: 'not_configured',
              },
            ],
          }),
        ),
      );
    }
    if (url === '/api/adapters/schemas') {
      return Promise.resolve(new Response(JSON.stringify({ schemas })));
    }
    if (url === '/api/adapters/xianyu_default/toggle' && init?.method === 'POST') {
      return Promise.resolve(
        new Response(
          JSON.stringify({
            instance_id: 'xianyu_default',
            channel: 'xianyu',
            running: false,
            healthy: false,
            detail: 'backend=mock',
          }),
        ),
      );
    }
    return Promise.reject(new Error(`Unexpected url: ${url}`));
  });
}

function renderPanel() {
  return render(
    <AuthProvider>
      <AdapterSchemaPanel />
    </AuthProvider>,
  );
}

describe('AdapterSchemaPanel', () => {
  afterEach(() => {
    delete window.desktopAPI;
    useToastStore.setState({ toasts: [] });
    vi.restoreAllMocks();
  });

  it('renders schemas, marks secrets as managed, hides toggle for unconfigured adapters, and toggles running adapters', async () => {
    const { api } = createDesktopAPI();
    window.desktopAPI = api;
    const fetchSpy = mockFetch({
      xianyu_default: [
        {
          key: 'XIANYU_COOKIE',
          label: '闲鱼 Cookie',
          field_type: 'string',
          default: null,
          required: false,
          is_secret: true,
          description: '仅经 Electron safeStorage 加密保存并注入环境变量',
          options: [],
        },
      ],
      qq_default: [],
    });

    const user = userEvent.setup();
    renderPanel();

    expect(await screen.findByText('xianyu_default')).toBeInTheDocument();
    expect(screen.getByText('密钥 · 系统钥匙串')).toBeInTheDocument();
    expect(screen.getByText('未配置')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /闲鱼 Cookie：设置 Cookie/ })).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: '停止' }));
    await waitFor(() => {
      expect(fetchSpy).toHaveBeenCalledWith(
        '/api/adapters/xianyu_default/toggle',
        expect.objectContaining({ method: 'POST', body: JSON.stringify({ enabled: false }) }),
      );
    });
    expect(await screen.findByRole('button', { name: '启动' })).toBeInTheDocument();
  });

  it('select 字段是按钮：点击展开模式快捷列表，点选后保存并更新当前模式', async () => {
    let backend = 'mock';
    const saveField = vi.fn(async (_token: string, _instance: string, _key: string, value: string) => {
      backend = value;
      return {
        ok: true as const,
        data: { ok: true, message: '已保存，重启后端后生效', restartRequired: true },
      };
    });
    const { api } = createDesktopAPI({ xianyuBackend: 'mock' }, {}, saveField);
    const originalRead = api.config.read;
    vi.mocked(originalRead).mockImplementation(async () => ({
      ok: true as const,
      data: {
        config: { ...DEFAULT_APP_CONFIG, xianyuBackend: backend as AppConfig['xianyuBackend'] },
        secrets: SECRETS,
      },
    }));
    window.desktopAPI = api;
    mockFetch({
      xianyu_default: [
        {
          key: 'XIANYU_BACKEND',
          label: '闲鱼后端模式',
          field_type: 'select',
          default: 'mock',
          required: false,
          is_secret: false,
          description: '默认 mock 无需登录态；真实账号切换为 pyxianyu',
          options: ['mock', 'pyxianyu'],
        },
      ],
      qq_default: [],
    });

    const user = userEvent.setup();
    renderPanel();

    const trigger = await screen.findByRole('button', { name: '闲鱼后端模式：mock' });
    expect(trigger).toHaveAttribute('aria-haspopup', 'listbox');
    expect(trigger).toHaveAttribute('aria-expanded', 'false');
    await user.click(trigger);

    expect(screen.getByRole('listbox', { name: '闲鱼后端模式 可选模式' })).toBeInTheDocument();
    const realOption = screen.getByRole('option', { name: /pyxianyu/ });
    expect(realOption).toHaveAttribute('aria-selected', 'false');
    await user.click(realOption);

    await waitFor(() => {
      expect(saveField).toHaveBeenCalledWith('tok', 'xianyu_default', 'XIANYU_BACKEND', 'pyxianyu');
    });
    expect(await screen.findByRole('button', { name: '闲鱼后端模式：pyxianyu' })).toBeInTheDocument();
    expect(screen.queryByRole('listbox')).not.toBeInTheDocument();
  });

  it('string 字段是按钮：点击后直接输入并保存，密钥值不回显且输入框保存后清空', async () => {
    let openid = '';
    const saveField = vi.fn(async (_token: string, _instance: string, key: string, value: string) => {
      if (key === 'QQ_TARGET_GROUP_OPENID') openid = value;
      return {
        ok: true as const,
        data: { ok: true, message: '已保存，重启后端后生效', restartRequired: true },
      };
    });
    const { api } = createDesktopAPI({ qqTargetGroupOpenid: '' }, {}, saveField);
    const originalRead = api.config.read;
    vi.mocked(originalRead).mockImplementation(async () => ({
      ok: true as const,
      data: {
        config: { ...DEFAULT_APP_CONFIG, qqTargetGroupOpenid: openid },
        secrets: SECRETS,
      },
    }));
    window.desktopAPI = api;
    mockFetch({
      xianyu_default: [],
      qq_default: [
        {
          key: 'QQ_TARGET_GROUP_OPENID',
          label: '目标群 OpenID',
          field_type: 'string',
          default: null,
          required: false,
          is_secret: false,
          description: '目标群 OpenID',
          options: [],
        },
        {
          key: 'QQ_BOT_SECRET',
          label: 'QQ Bot AppSecret',
          field_type: 'string',
          default: null,
          required: false,
          is_secret: true,
          description: '',
          options: [],
        },
      ],
    });

    const user = userEvent.setup();
    renderPanel();

    const openidButton = await screen.findByRole('button', {
      name: '目标群 OpenID：未设置，点击输入',
    });
    await user.click(openidButton);
    const input = screen.getByLabelText('输入 目标群 OpenID');
    await user.type(input, 'group-openid-1');
    await user.click(screen.getByRole('button', { name: '保存' }));

    await waitFor(() => {
      expect(saveField).toHaveBeenCalledWith('tok', 'qq_default', 'QQ_TARGET_GROUP_OPENID', 'group-openid-1');
    });
    expect(
      await screen.findByRole('button', { name: '目标群 OpenID：group-openid-1，点击输入' }),
    ).toBeInTheDocument();

    // 密钥字段：点击后输入，保存后清空输入框且页面不出现明文
    await user.click(screen.getByRole('button', { name: 'QQ Bot AppSecret：设置，点击输入' }));
    const secretInput = screen.getByLabelText('输入 QQ Bot AppSecret');
    expect(secretInput).toHaveAttribute('type', 'password');
    await user.type(secretInput, 'very-secret-value');
    await user.click(screen.getByRole('button', { name: '保存' }));
    await waitFor(() => {
      expect(saveField).toHaveBeenCalledWith('tok', 'qq_default', 'QQ_BOT_SECRET', 'very-secret-value');
    });
    expect(screen.queryByDisplayValue('very-secret-value')).not.toBeInTheDocument();
    expect(screen.queryByText('very-secret-value')).not.toBeInTheDocument();
  });

  it('未知或非 string/select 字段保持只读展示', async () => {
    const { api } = createDesktopAPI();
    window.desktopAPI = api;
    mockFetch({
      xianyu_default: [],
      qq_default: [
        {
          key: 'QQ_WS_ENABLED',
          label: '启用 WebSocket 网关',
          field_type: 'boolean',
          default: false,
          required: false,
          is_secret: false,
          description: '',
          options: [],
        },
        {
          key: 'UNKNOWN_STRING',
          label: '未知字段',
          field_type: 'string',
          default: null,
          required: false,
          is_secret: false,
          description: '',
          options: [],
        },
      ],
    });
    renderPanel();
    expect(await screen.findByText('启用 WebSocket 网关')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /启用 WebSocket 网关/ })).not.toBeInTheDocument();
    expect(screen.getByText('未知字段')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /未知字段/ })).not.toBeInTheDocument();
  });
});
