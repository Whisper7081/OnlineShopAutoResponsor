import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError } from '../api/errors';
import * as rulesApi from '../api/rules';
import Toaster from '../components/Toaster';
import { useToastStore } from '../stores/toastStore';
import RulesAndItemsPage from './RulesAndItemsPage';

vi.mock('../api/rules');

function renderPage() {
  return render(
    <>
      <RulesAndItemsPage />
      <Toaster />
    </>,
  );
}

describe('RulesAndItemsPage', () => {
  beforeEach(() => {
    useToastStore.setState({ toasts: [] });
    vi.mocked(rulesApi.getHealth).mockResolvedValue({
      status: 'ok',
      rules_sha256: 'sha-old-111',
      session_backend: 'memory',
      xianyu_backend: 'mock',
      llm_active: 'deepseek',
      qq_configured: false,
      learning_enabled: true,
    });
    vi.mocked(rulesApi.listItemKnowledge).mockResolvedValue({ count: 0, items: [] });
  });

  it('展示当前规则版本并在二次确认后重载记录历史', async () => {
    vi.mocked(rulesApi.reloadRules).mockResolvedValue({
      sha256: 'sha-new-222',
      loaded_at: '2026-12-14T12:00:00+00:00',
      path: 'agent/reply-rules.md',
    });

    renderPage();
    expect(await screen.findByText('sha-old-111')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: '重新加载规则' }));
    expect(rulesApi.reloadRules).not.toHaveBeenCalled();

    const dialog = screen.getByRole('dialog');
    await userEvent.click(within(dialog).getByRole('button', { name: '确认重载' }));

    expect(await screen.findAllByText('sha-new-222')).toHaveLength(2);
    expect(screen.getByText('本次重载记录')).toBeInTheDocument();
  });

  it('查询商品详情，404 时展示不编造提示', async () => {
    vi.mocked(rulesApi.getItemInfo)
      .mockResolvedValueOnce({
        item_id: 'item-1',
        title: '定制亚克力立牌',
        description: '支持来图定制',
        price: '39.9',
        condition: '全新',
        attributes: { 材质: '亚克力' },
        image_urls: ['https://example.com/1.png'],
      })
      .mockRejectedValueOnce(new ApiError('http', 404));

    renderPage();
    const input = screen.getByPlaceholderText('输入闲鱼商品 ID');
    await userEvent.type(input, 'item-1');
    await userEvent.click(screen.getByRole('button', { name: '查询商品' }));
    expect(await screen.findByText('定制亚克力立牌')).toBeInTheDocument();
    expect(screen.getByText('材质：亚克力')).toBeInTheDocument();

    await userEvent.clear(input);
    await userEvent.type(input, 'missing');
    await userEvent.click(screen.getByRole('button', { name: '查询商品' }));
    expect(await screen.findByText(/未找到该商品/)).toBeInTheDocument();
  });

  it('分析高频问题并展示规则缺口与排行', async () => {
    vi.mocked(rulesApi.getMonitorQuestions).mockResolvedValue({
      days: 7,
      scanned_messages: 12,
      question_messages: 5,
      questions: [
        {
          question: '支持来图定制吗',
          count: 4,
          buyer_count: 3,
          last_seen: '2026-12-14T10:00:00+00:00',
          topics: ['定制'],
        },
      ],
      topics: [
        { topic: '定制', question_count: 4, rules_covered: false, item_covered: null, gap: true },
      ],
      gaps: [
        { topic: '定制', question_count: 4, rules_covered: false, item_covered: null, gap: true },
      ],
      item_id: null,
      item_found: null,
      generated_at: '2026-12-14T12:00:00+00:00',
    });

    renderPage();
    await userEvent.click(screen.getByRole('button', { name: '分析高频问题' }));
    expect(await screen.findByText('支持来图定制吗')).toBeInTheDocument();
    expect(screen.getByText(/规则未覆盖/)).toBeInTheDocument();
  });

  it('读取看板：展示抓取指标并明确标注抓取值', async () => {
    vi.mocked(rulesApi.getDashboard).mockResolvedValue({
      ok: true,
      source: 'scraped',
      url: 'https://example.com/dashboard',
      title: '鱼小铺看板',
      fetched_at: '2026-12-15T12:00:00+00:00',
      metrics: [{ label: '销售额', value: '100' }],
      text_excerpt: '销售额 100',
      note: '抓取值（只读，非闲鱼官方 API 数据）',
      error: null,
    });

    renderPage();
    await userEvent.click(screen.getByRole('button', { name: '读取看板' }));
    expect(await screen.findByText('标题：鱼小铺看板')).toBeInTheDocument();
    expect(screen.getByText('销售额')).toBeInTheDocument();
    expect(screen.getAllByText(/抓取值/).length).toBeGreaterThan(0);
  });

  it('看板未启用时展示可读原因', async () => {
    vi.mocked(rulesApi.getDashboard).mockResolvedValue({
      ok: false,
      source: 'scraped',
      url: '',
      title: '',
      fetched_at: '',
      metrics: [],
      text_excerpt: '',
      note: '看板抓取未启用（DASHBOARD_ENABLED=false）',
      error: '未启用',
    });

    renderPage();
    await userEvent.click(screen.getByRole('button', { name: '读取看板' }));
    expect(await screen.findByText(/未获取到看板数据/)).toHaveTextContent('未启用');
  });
});
