import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { DEFAULT_APP_CONFIG } from '../../shared/config';
import type { DesktopAPI } from '../../shared/ipc';
import * as adaptersApi from '../api/adapters';
import * as rulesApi from '../api/rules';
import * as settingsApi from '../api/settings';
import { AuthProvider } from '../auth/AuthProvider';
import { useToastStore } from '../stores/toastStore';
import AgentWorkbenchPage from './AgentWorkbenchPage';

vi.mock('../api/adapters');
vi.mock('../api/rules');
vi.mock('../api/settings');

const TRACE = {
  ts: '2026-12-25T05:00:00+00:00',
  umo: 'xianyu_default:buyer:debug_buyer_1',
  event_id: 'evt-debug-1',
  matched_rules: ['实价不议价'],
  steps: [
    {
      step: 1,
      kind: 'tool_call',
      tool_name: 'get_item_knowledge',
      access: 'read',
      summary: '查商品知识库',
      ok: true,
      duration_ms: 12,
    },
  ],
  guard_blocked: true,
  guard_reasons: ['价格或让价承诺'],
  escalated: true,
  escalation_reason: 'guard:price',
  total_ms: 25,
};

function renderPage() {
  return render(
    <AuthProvider>
      <MemoryRouter initialEntries={['/agent']}>
        <AgentWorkbenchPage />
      </MemoryRouter>
    </AuthProvider>,
  );
}

describe('AgentWorkbenchPage', () => {
  beforeEach(() => {
    vi.resetAllMocks();
    useToastStore.setState({ toasts: [] });
    window.desktopAPI = {
      auth: {
        getStatus: vi.fn(async () => ({
          ok: true as const,
          data: {
            hasPassword: true,
            hasRecovery: true,
            recoveryQuestion: '我的第一只宠物叫什么？',
            lockedUntil: null,
            retryAfterSeconds: 0,
            attemptsRemaining: 3,
            lockoutStage: 0,
            trustedDevice: true,
          },
        })),
        autoLogin: vi.fn(async () => ({
          ok: true as const,
          data: { token: 'tok-workbench', expiresAt: null },
        })),
        rememberDevice: vi.fn(),
        forgetDevice: vi.fn(),
        setup: vi.fn(),
        verify: vi.fn(),
        recover: vi.fn(),
        setRecovery: vi.fn(),
        changePassword: vi.fn(),
        logout: vi.fn(),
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
              wechatNotifyTargetsConfigured: false,
              wechatAdminUserIdsConfigured: false,
              embeddingApiKeyConfigured: false,
            },
          },
        })),
        save: vi.fn(),
        testQq: vi.fn(),
        fetchProviderModels: vi.fn(),
        setAdapterField: vi.fn(),
      },
      backend: { restart: vi.fn(), getStatus: vi.fn(), openLog: vi.fn(), onStatusChange: vi.fn() },
      xianyu: { openLogin: vi.fn() },
    } as unknown as DesktopAPI;
    vi.mocked(settingsApi.getLlmProviders).mockResolvedValue({
      active: 'deepseek',
      providers: [
        {
          name: 'deepseek',
          model: 'deepseek-flash',
          active: true,
          failures: 2,
          last_error: 'LLMError: upstream timeout',
          roles: ['chat_fast', 'chat_agent'],
        },
        {
          name: 'qwen',
          model: 'qwen-plus',
          active: false,
          failures: 0,
          last_error: null,
          roles: [],
        },
      ],
    });
    vi.mocked(settingsApi.testLlmProvider).mockImplementation(async (name) =>
      name === 'deepseek'
        ? {
            ok: true,
            name,
            model: 'deepseek-flash',
            latency_ms: 620,
            detail: '连接成功',
          }
        : {
            ok: false,
            name,
            model: 'qwen-plus',
            latency_ms: 80,
            detail: 'LLMError: invalid key ***',
          },
    );
    vi.mocked(settingsApi.switchLlmProvider).mockResolvedValue({
      active: 'qwen',
      providers: [
        {
          name: 'deepseek',
          model: 'deepseek-flash',
          active: false,
          failures: 2,
          last_error: 'LLMError: upstream timeout',
          roles: ['chat_fast', 'chat_agent'],
        },
        {
          name: 'qwen',
          model: 'qwen-plus',
          active: true,
          failures: 0,
          last_error: null,
          roles: [],
        },
      ],
    });
    vi.mocked(rulesApi.getHealth).mockResolvedValue({
      status: 'ok',
      rules_sha256: 'hash',
      session_backend: 'memory',
      xianyu_backend: 'mock',
      llm_active: 'deepseek',
      qq_configured: false,
      learning_enabled: false,
    });
    vi.mocked(adaptersApi.getAgentTraces).mockResolvedValue({
      umo: '',
      count: 1,
      traces: [TRACE],
    });
    vi.mocked(adaptersApi.simulateInbound).mockResolvedValue({
      status: 'replied',
      reply: '亲，这款有现货。',
      reason: null,
    });
    vi.mocked(adaptersApi.getAdapterSchemas).mockResolvedValue({ schemas: {} });
    vi.mocked(adaptersApi.listAdapters).mockResolvedValue({ count: 0, adapters: [] });
    vi.mocked(adaptersApi.listMcpTools).mockResolvedValue({
      server_count: 0,
      tool_count: 0,
      servers: [],
    });
    vi.mocked(adaptersApi.listPersonas).mockResolvedValue({ count: 0, personas: [] });
    vi.mocked(adaptersApi.listPlugins).mockResolvedValue({ count: 0, plugins: [] });
    vi.mocked(adaptersApi.listSchedulerJobs).mockResolvedValue({ count: 0, jobs: [] });
  });

  afterEach(() => {
    delete window.desktopAPI;
  });

  it('shows model runtime state, tests connectivity, switches provider and links to settings', async () => {
    const user = userEvent.setup();
    renderPage();

    const deepseek = await screen.findByRole('article', { name: '运行态供应商 deepseek' });
    expect(within(deepseek).getByText('deepseek-flash')).toBeInTheDocument();
    expect(within(deepseek).getByText('chat_fast')).toBeInTheDocument();
    expect(within(deepseek).getByText('失败 2 次')).toBeInTheDocument();
    expect(within(deepseek).getByText(/LLMError: upstream timeout/)).toBeInTheDocument();
    expect(
      screen.getByRole('link', { name: '前往系统设置编辑模型与密钥' }),
    ).toHaveAttribute('href', '/settings');

    await user.click(within(deepseek).getByRole('button', { name: '测试连接' }));
    expect(await within(deepseek).findByText('OK · 620ms')).toBeInTheDocument();
    expect(settingsApi.testLlmProvider).toHaveBeenCalledWith('deepseek');

    const qwen = screen.getByRole('article', { name: '运行态供应商 qwen' });
    expect(within(qwen).getByText('通用兜底')).toBeInTheDocument();
    await user.click(within(qwen).getByRole('button', { name: '测试连接' }));
    expect(await within(qwen).findByText('连接失败 · LLMError: invalid key ***')).toBeInTheDocument();
    await user.click(within(qwen).getByRole('button', { name: '切换' }));

    expect(settingsApi.switchLlmProvider).toHaveBeenCalledWith('qwen');
    expect(await screen.findByText(/当前激活：/)).toHaveTextContent('qwen');
    expect(within(qwen).getByRole('button', { name: '当前使用' })).toBeDisabled();
    expect(within(deepseek).getByRole('button', { name: '切换' })).toBeEnabled();
  });

  it('opens extension control panes and provides a shortcut to their settings', async () => {
    const user = userEvent.setup();
    renderPage();

    await screen.findByRole('article', { name: '运行态供应商 deepseek' });
    await user.click(screen.getByRole('tab', { name: '扩展控制面' }));

    expect(await screen.findByText('通用接入配置（Schema 驱动）')).toBeInTheDocument();
    expect(screen.getByText(/Agent 扩展控制面/)).toBeInTheDocument();
    expect(screen.getByText('暂未配置 MCP Server')).toBeInTheDocument();
    expect(
      screen.getByRole('link', { name: '前往系统设置编辑 MCP/人设' }),
    ).toHaveAttribute('href', '/settings');
  });

  it('runs a mock sandbox round, shows status/reason, expands traces and auto-refreshes', async () => {
    const user = userEvent.setup();
    renderPage();
    await screen.findByRole('article', { name: '运行态供应商 deepseek' });
    await user.click(screen.getByRole('tab', { name: /在线调试沙盒/ }));

    expect(await screen.findByText(/当前为 mock 调试通道/)).toBeInTheDocument();
    expect(await screen.findByText('实价不议价')).toBeInTheDocument();
    expect(screen.getByText(/拦截原因：价格或让价承诺/)).toBeInTheDocument();
    expect(screen.getByText(/转人工原因：guard:price/)).toBeInTheDocument();
    expect(screen.getAllByText(/xianyu_default:buyer:debug_buyer_1/).length).toBeGreaterThan(0);

    await user.click(screen.getByText('展开调用链（1 步）'));
    expect(screen.getByText('get_item_knowledge')).toBeInTheDocument();
    expect(screen.getByText('成功')).toBeInTheDocument();
    expect(screen.getByText('12 ms')).toBeInTheDocument();
    expect(screen.getByText('查商品知识库')).toBeInTheDocument();

    await user.type(screen.getByLabelText(/消息内容/), '这款有现货吗？');
    await user.click(screen.getByRole('button', { name: '发送模拟消息' }));

    expect(await screen.findByText('亲，这款有现货。')).toBeInTheDocument();
    expect(screen.getByText('replied')).toBeInTheDocument();
    expect(screen.getByText('reason: 无')).toBeInTheDocument();
    expect(adaptersApi.simulateInbound).toHaveBeenCalledWith(
      expect.objectContaining({
        buyer_id: 'debug_buyer_1',
        text: '这款有现货吗？',
        msg_id: expect.stringMatching(/^sim-\d+$/),
      }),
    );
    await waitFor(() => expect(adaptersApi.getAgentTraces).toHaveBeenCalledTimes(2));
    expect(screen.getByLabelText(/消息内容/)).toHaveValue('');
  });

  it('filters global traces by UMO and clears the filter to query all', async () => {
    const user = userEvent.setup();
    renderPage();
    await screen.findByRole('article', { name: '运行态供应商 deepseek' });
    await user.click(screen.getByRole('tab', { name: /在线调试沙盒/ }));
    await screen.findByText('实价不议价');

    const filter = screen.getByLabelText('按 UMO 筛选 Trace');
    await user.type(filter, 'xianyu_default:buyer:debug_buyer_1');
    await user.click(screen.getByRole('button', { name: '筛选' }));
    await waitFor(() =>
      expect(adaptersApi.getAgentTraces).toHaveBeenLastCalledWith(
        50,
        'xianyu_default:buyer:debug_buyer_1',
        expect.anything(),
      ),
    );
    expect(await screen.findByText(/筛选 UMO：xianyu_default:buyer:debug_buyer_1/)).toBeInTheDocument();

    await user.clear(filter);
    await user.click(screen.getByRole('button', { name: '筛选' }));
    await waitFor(() =>
      expect(adaptersApi.getAgentTraces).toHaveBeenLastCalledWith(
        50,
        '',
        expect.anything(),
      ),
    );
    expect(await screen.findByText('全部最近轨迹')).toBeInTheDocument();
  });

  it('blocks simulation and clearly warns when the Xianyu channel is real mode', async () => {
    vi.mocked(rulesApi.getHealth).mockResolvedValue({
      status: 'ok',
      rules_sha256: 'hash',
      session_backend: 'memory',
      xianyu_backend: 'pyxianyu',
      llm_active: 'deepseek',
      qq_configured: false,
      learning_enabled: false,
    });
    const user = userEvent.setup();
    renderPage();
    await screen.findByRole('article', { name: '运行态供应商 deepseek' });
    await user.click(screen.getByRole('tab', { name: /在线调试沙盒/ }));

    expect(
      await screen.findByText(
        /当前闲鱼通道为真实模式（pyxianyu），为防止误发真实买家消息，在线模拟仅在 mock 通道下可用/,
      ),
    ).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '发送模拟消息' })).toBeDisabled();
    fireEvent.change(screen.getByLabelText(/消息内容/), { target: { value: '不应发送' } });
    expect(adaptersApi.simulateInbound).not.toHaveBeenCalled();
  });
});
