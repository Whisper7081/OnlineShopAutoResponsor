import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import * as alertsApi from '../api/alerts';
import * as learningApi from '../api/learning';
import * as overviewApi from '../api/overview';
import * as rulesApi from '../api/rules';
import * as settingsApi from '../api/settings';
import * as xianyuApi from '../api/xianyu';
import Toaster from '../components/Toaster';
import { useToastStore } from '../stores/toastStore';
import OverviewPage from './OverviewPage';

vi.mock('../api/overview');
vi.mock('../api/settings');
vi.mock('../api/xianyu');
vi.mock('../api/alerts');
vi.mock('../api/rules');
vi.mock('../api/learning');

function mockOverview(days = 7) {
  return {
    days,
    generated_at: '2026-12-19T09:00:00Z',
    data_note: '以下统计均来自本地审计日志、会话记录与学习档案，不含闲鱼官方交易/物流数据。',
    sessions: { total: 12, auto: 9, paused: 2, closed: 1 },
    customers: {
      total_profiles: 8,
      with_customization: 3,
      received: 2,
      deletable: 1,
      playbook_entries: 4,
      total_playbook_hits: 19,
    },
    today: {
      date: '2026-12-19',
      inbound_messages: 5,
      auto_replies: 4,
      customizations: 1,
      escalations: 1,
      rate_limited: 0,
      alerts: 0,
    },
    window_totals: {
      date: '2026-12-13~2026-12-19',
      inbound_messages: 30,
      auto_replies: 24,
      customizations: 4,
      escalations: 6,
      rate_limited: 2,
      alerts: 1,
    },
    auto_reply_rate: 0.8,
    daily: [
      {
        date: '2026-12-18',
        inbound_messages: 10,
        auto_replies: 8,
        customizations: 1,
        escalations: 2,
        rate_limited: 1,
        alerts: 0,
      },
      {
        date: '2026-12-19',
        inbound_messages: 20,
        auto_replies: 16,
        customizations: 3,
        escalations: 4,
        rate_limited: 1,
        alerts: 1,
      },
    ],
    escalation_reasons: [
      { reason: '价格承诺拦截', count: 4 },
      { reason: 'LLM 调用失败', count: 2 },
    ],
    channels: [
      {
        channel: 'qq',
        notify_ok: 5,
        notify_failed: 1,
        commands: 3,
        chat_answers: 2,
        nl_confirmed: 1,
        conflicts: 2,
      },
      {
        channel: 'wecom',
        notify_ok: 4,
        notify_failed: 0,
        commands: 2,
        chat_answers: 1,
        nl_confirmed: 1,
        conflicts: 0,
      },
      {
        channel: 'wechat',
        notify_ok: 3,
        notify_failed: 1,
        commands: 2,
        chat_answers: 0,
        nl_confirmed: 0,
        conflicts: 1,
      },
    ],
    hot_items: [
      {
        item_id: 'item-1',
        title: '手工皮具钱包',
        buyer_count: 5,
        has_notes: true,
        image_count: 2,
      },
    ],
  };
}

describe('OverviewPage', () => {
  beforeEach(() => {
    useToastStore.setState({ toasts: [] });
    vi.mocked(overviewApi.getMonitorOverview).mockImplementation(async (days = 7) =>
      mockOverview(days),
    );
    vi.mocked(xianyuApi.getXianyuStatus).mockResolvedValue({
      backend: 'mock',
      connected: true,
      cookie_configured: true,
      unb_masked: '12***89',
      auth_detail: 'ok',
    });
    vi.mocked(settingsApi.getLlmProviders).mockResolvedValue({
      active: 'deepseek',
      providers: [
        { name: 'deepseek', model: 'deepseek-chat', active: true, failures: 0, last_error: null },
      ],
    });
    vi.mocked(settingsApi.getQqStatus).mockResolvedValue({
      configured: true,
      admin_count: 2,
      commands_ready: true,
      ws_enabled: true,
      ws_connected: true,
      last_ws_event_at: null,
      last_ws_error: null,
    });
    vi.mocked(settingsApi.getWecomStatus).mockResolvedValue({
      configured: true,
      bot_configured: true,
      webhook_configured: true,
      callback_configured: false,
      target_chat_configured: true,
      admin_count: 1,
      commands_ready: true,
      ws_enabled: true,
      ws_connected: true,
      last_ws_event_at: null,
      last_ws_error: null,
      notify_transport: 'auto',
      transport: 'websocket',
    });
    vi.mocked(settingsApi.getWechatStatus).mockResolvedValue({
      configured: true,
      notify_target_count: 2,
      logged_in: true,
      ready: true,
      last_error: null,
      commands_ready: true,
      admin_count: 1,
    });
    vi.mocked(rulesApi.getMonitorQuestions).mockResolvedValue({
      days: 7,
      scanned_messages: 30,
      question_messages: 10,
      questions: [
        {
          question: '能刻字吗',
          count: 4,
          buyer_count: 3,
          last_seen: '2026-12-19',
          topics: ['定制'],
        },
      ],
      topics: [],
      gaps: [
        {
          topic: '发货',
          question_count: 3,
          rules_covered: false,
          item_covered: null,
          gap: true,
        },
      ],
      item_id: null,
      item_found: null,
      generated_at: '2026-12-19T09:00:00Z',
    });
    vi.mocked(learningApi.listPlaybook).mockResolvedValue({
      count: 1,
      entries: [
        {
          entry_id: 'p1',
          trigger: '定制刻字',
          reply: '支持定制，请发内容',
          source: 'human',
          created_at: '2026-12-19',
          hits: 12,
        },
      ],
    });
    vi.mocked(alertsApi.listAlerts).mockResolvedValue({
      count: 1,
      alerts: [
        {
          ts: '2026-12-19T09:00:00Z',
          kind: 'escalation',
          event: 'agent.escalated',
          buyer_id: 'b1',
          msg_id: 'm1',
          summary: '买家询价需人工接管',
          result: 'paused',
          detail: {},
        },
      ],
    });
    vi.mocked(rulesApi.getDashboard).mockResolvedValue({
      ok: true,
      source: 'playwright',
      url: 'https://example.invalid',
      title: '鱼小铺看板',
      fetched_at: '2026-12-19T09:05:00Z',
      metrics: [{ label: '今日访客', value: '128' }],
      text_excerpt: '',
      note: '以下为页面抓取值，非闲鱼官方 API。',
      error: null,
    });
  });

  it('渲染运营总览 KPI、三通道状态、趋势、原因分布、防冲突统计与热门数据', async () => {
    render(
      <MemoryRouter>
        <OverviewPage />
        <Toaster />
      </MemoryRouter>,
    );

    expect(await screen.findByText('运营总览看板')).toBeInTheDocument();
    expect(await screen.findByText(/托管率 80\.0%/)).toBeInTheDocument();
    expect(screen.getByText('价格承诺拦截')).toBeInTheDocument();
    expect(screen.getAllByText('QQ 官方 Bot').length).toBe(2);
    expect(screen.getAllByText('企业微信 Bot').length).toBe(2);
    expect(screen.getAllByText('个人微信').length).toBe(2);
    expect(screen.getByText('冲突拦截')).toBeInTheDocument();
    expect(screen.getByText('手工皮具钱包')).toBeInTheDocument();
    expect(screen.getByText(/缺口：发货/)).toBeInTheDocument();
    expect(screen.getByText('定制刻字')).toBeInTheDocument();
    expect(screen.getByText('买家询价需人工接管')).toBeInTheDocument();
    expect(screen.getByRole('img', { name: '每日消息与自动回复趋势图' })).toBeInTheDocument();
  });

  it('支持切换时间窗口并按需触发 P3 抓取值读取', async () => {
    render(
      <MemoryRouter>
        <OverviewPage />
        <Toaster />
      </MemoryRouter>,
    );
    await screen.findByText('运营总览看板');

    await userEvent.click(screen.getByRole('button', { name: '近 14 天' }));
    expect(overviewApi.getMonitorOverview).toHaveBeenCalledWith(14, expect.any(AbortSignal));

    expect(rulesApi.getDashboard).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole('button', { name: '读取抓取值' }));
    expect(rulesApi.getDashboard).toHaveBeenCalledTimes(1);
    expect(await screen.findByText('今日访客（抓取值）')).toBeInTheDocument();
    expect(screen.getByText('128')).toBeInTheDocument();
  });
});
