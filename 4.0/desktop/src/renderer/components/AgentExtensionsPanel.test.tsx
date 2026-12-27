import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import * as adaptersApi from '../api/adapters';
import AgentExtensionsPanel from './AgentExtensionsPanel';

vi.mock('../api/adapters');

describe('AgentExtensionsPanel', () => {
  beforeEach(() => {
    vi.resetAllMocks();
  });

  it('renders MCP tools, personas, plugins and scheduler jobs and toggles them', async () => {
    vi.mocked(adaptersApi.listMcpTools).mockResolvedValue({
      server_count: 1,
      tool_count: 2,
      servers: [
        {
          name: 'express',
          transport: 'http',
          connected: true,
          tool_count: 2,
          last_error: null,
          tools: [
            { name: 'mcp_express__track', raw_name: 'track', access: 'read', description: '查快递' },
            { name: 'mcp_express__ticket', raw_name: 'ticket', access: 'write', description: '建工单' },
          ],
        },
      ],
    });
    vi.mocked(adaptersApi.listPersonas).mockResolvedValue({
      count: 1,
      personas: [
        {
          persona_id: 'default_support',
          name: '默认闲鱼客服',
          umo_prefixes: [],
          has_appendix: false,
        },
      ],
    });
    vi.mocked(adaptersApi.listPlugins).mockResolvedValue({
      count: 1,
      plugins: [
        {
          plugin_id: 'blocker',
          name: '拦截插件',
          version: '1.0.0',
          description: '拦截垃圾消息',
          enabled: true,
        },
      ],
    });
    vi.mocked(adaptersApi.listSchedulerJobs).mockResolvedValue({
      count: 1,
      jobs: [
        {
          job_id: 'daily_check',
          name: '每日巡检',
          umo: 'qq_default:group:G1',
          interval_seconds: 60,
          enabled: true,
          description: '',
          run_count: 3,
          last_run_at: null,
          last_error: null,
        },
      ],
    });
    vi.mocked(adaptersApi.togglePlugin).mockResolvedValue({
      plugin_id: 'blocker',
      name: '拦截插件',
      version: '1.0.0',
      description: '拦截垃圾消息',
      enabled: false,
    });
    vi.mocked(adaptersApi.toggleSchedulerJob).mockResolvedValue({
      job_id: 'daily_check',
      name: '每日巡检',
      umo: 'qq_default:group:G1',
      interval_seconds: 60,
      enabled: false,
      description: '',
      run_count: 3,
      last_run_at: null,
      last_error: null,
    });

    render(<AgentExtensionsPanel />);

    expect(await screen.findByText('mcp_express__track')).toBeInTheDocument();
    expect(screen.getByText('写入')).toBeInTheDocument();
    expect(screen.getByText('默认闲鱼客服')).toBeInTheDocument();
    expect(screen.getByText('拦截插件')).toBeInTheDocument();
    expect(screen.getByText('每日巡检')).toBeInTheDocument();

    const stopButtons = screen.getAllByRole('button', { name: '停用' });
    fireEvent.click(stopButtons[0]);
    await waitFor(() =>
      expect(adaptersApi.togglePlugin).toHaveBeenCalledWith('blocker', { enabled: false }),
    );

    fireEvent.click(stopButtons[1]);
    await waitFor(() =>
      expect(adaptersApi.toggleSchedulerJob).toHaveBeenCalledWith('daily_check', { enabled: false }),
    );
  });

  it('renders empty states cleanly', async () => {
    vi.mocked(adaptersApi.listMcpTools).mockResolvedValue({
      server_count: 0,
      tool_count: 0,
      servers: [],
    });
    vi.mocked(adaptersApi.listPersonas).mockResolvedValue({ count: 0, personas: [] });
    vi.mocked(adaptersApi.listPlugins).mockResolvedValue({ count: 0, plugins: [] });
    vi.mocked(adaptersApi.listSchedulerJobs).mockResolvedValue({ count: 0, jobs: [] });

    render(<AgentExtensionsPanel />);

    expect(await screen.findByText('暂未配置 MCP Server')).toBeInTheDocument();
    expect(screen.getByText('暂无人设数据')).toBeInTheDocument();
    expect(screen.getByText('暂无已注册插件')).toBeInTheDocument();
    expect(screen.getByText('暂无已注册定时任务')).toBeInTheDocument();
  });
});
