import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError } from '../api/errors';
import * as learningApi from '../api/learning';
import Toaster from '../components/Toaster';
import { useToastStore } from '../stores/toastStore';
import LearningPage from './LearningPage';

vi.mock('../api/learning');

function renderPage() {
  return render(
    <>
      <LearningPage />
      <Toaster />
    </>,
  );
}

describe('LearningPage', () => {
  beforeEach(() => {
    useToastStore.setState({ toasts: [] });
    vi.mocked(learningApi.listProfiles).mockResolvedValue({
      count: 1,
      profiles: [
        {
          buyer_id: 'buyer-9',
          nick: '小王',
          message_count: 5,
          customizations: 1,
          human_replies: 2,
          key_points: ['要加急'],
          last_seen: '2026-12-14T08:00:00+00:00',
          received_at: null,
          days_since_received: null,
          deletable: false,
        },
      ],
    });
    vi.mocked(learningApi.listSummaries).mockResolvedValue({
      summaries: [{ date: '2026-12-14', content: '今日咨询 5 人次' }],
    });
    vi.mocked(learningApi.listPlaybook).mockResolvedValue({
      count: 1,
      entries: [
        {
          entry_id: 'p1',
          trigger: '定制周期',
          reply: '常规 3-5 天制作完成',
          source: 'human',
          created_at: '2026-12-14T09:00:00+00:00',
          hits: 4,
        },
      ],
    });
  });

  it('支持标记已收货与人工删除客户档案（均需二次确认）', async () => {
    vi.mocked(learningApi.markProfileReceived).mockResolvedValue({
      buyer_id: 'buyer-9',
      nick: '小王',
      message_count: 5,
      customizations: 1,
      human_replies: 2,
      key_points: ['要加急'],
      last_seen: '2026-12-14T08:00:00+00:00',
      received_at: '2026-12-14T12:00:00+00:00',
      days_since_received: 0,
      deletable: false,
    });
    vi.mocked(learningApi.deleteProfile).mockResolvedValue({ buyer_id: 'buyer-9', deleted: true });

    renderPage();
    expect(await screen.findByText('buyer-9')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: '标记已收货' }));
    await userEvent.click(
      within(screen.getByRole('dialog')).getByRole('button', { name: '确认标记' }),
    );
    expect(await screen.findByText('已收货 0 天')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: '删除档案' }));
    expect(learningApi.deleteProfile).not.toHaveBeenCalled();
    await userEvent.click(
      within(screen.getByRole('dialog')).getByRole('button', { name: '确认删除' }),
    );
    expect(learningApi.deleteProfile).toHaveBeenCalledWith('buyer-9');
    expect(await screen.findByText('暂无客户档案')).toBeInTheDocument();
  });

  it('默认预览三条要点，支持展开完整长文本并收起，且不会误开客户记录', async () => {
    const longPoint = '这是用于验证长文本展示的测试要点。'.repeat(20);
    const points = [longPoint, '第二条测试要点', '第三条测试要点', '第四条测试要点'];
    vi.mocked(learningApi.listProfiles).mockResolvedValue({
      count: 1,
      profiles: [
        {
          buyer_id: 'preview-buyer',
          nick: '测试客户',
          message_count: 60,
          customizations: 0,
          human_replies: 0,
          key_points: points,
          last_seen: '2027-01-02T08:00:00+00:00',
          received_at: null,
          days_since_received: null,
          deletable: false,
        },
      ],
    });
    vi.mocked(learningApi.getBuyerRecord).mockClear();

    renderPage();
    expect(await screen.findByText(longPoint)).toHaveAttribute('title', longPoint);
    expect(screen.getByText('第三条测试要点')).toBeInTheDocument();
    expect(screen.queryByText('第四条测试要点')).not.toBeInTheDocument();
    const expand = screen.getByRole('button', { name: '展开全部要点（4）' });
    expect(expand).toHaveAttribute('aria-expanded', 'false');

    await userEvent.click(expand);
    expect(screen.getByText('第四条测试要点')).toBeInTheDocument();
    expect(screen.getByText(longPoint)).not.toHaveAttribute('title');
    const collapse = screen.getByRole('button', { name: '收起要点' });
    expect(collapse).toHaveAttribute('aria-expanded', 'true');
    expect(learningApi.getBuyerRecord).not.toHaveBeenCalled();

    await userEvent.click(collapse);
    expect(screen.queryByText('第四条测试要点')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: '查看记录' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '标记已收货' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '删除档案' })).toBeInTheDocument();
  });

  it('支持切换每日总结与话术库标签页', async () => {
    renderPage();
    await screen.findByText('buyer-9');

    await userEvent.click(screen.getByRole('tab', { name: '每日总结' }));
    expect(await screen.findByText('今日咨询 5 人次')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('tab', { name: '话术库' }));
    expect(await screen.findByText('常规 3-5 天制作完成')).toBeInTheDocument();
  });

  it('后端学习模块未启用（503）时展示开启指引', async () => {
    vi.mocked(learningApi.listProfiles).mockRejectedValue(new ApiError('http', 503));
    renderPage();
    expect(await screen.findByText(/本地学习模块当前未启用/)).toBeInTheDocument();
  });

  it('支持搜索客户并点击打开完整记录看板（聊天/商品/订单/图片预览）', async () => {
    vi.mocked(learningApi.getBuyerRecord).mockResolvedValue({
      profile: {
        buyer_id: 'buyer-9',
        nick: '小王',
        message_count: 5,
        customizations: 1,
        human_replies: 2,
        key_points: ['要加急'],
        last_seen: '2026-12-14T08:00:00+00:00',
        received_at: null,
        days_since_received: null,
        deletable: false,
        item_ids: ['item-99'],
        order_count: 1,
        image_count: 1,
      },
      session_state: 'auto',
      items: [
        {
          item_id: 'item-99',
          title: '定制刻字钱包',
          price: '¥128',
          has_notes: true,
          image_url: 'https://img.example/item.jpg',
        },
      ],
      orders: [
        {
          order_id: 'ord-1',
          ts: '2026-12-14T08:00:00+00:00',
          kind: 'customization',
          item_id: 'item-99',
          summary: '定制刻字并上传参考图',
          status: 'pending',
          image_urls: ['https://img.example/order1.jpg'],
        },
      ],
      images: [
        {
          media_id: 'img-1',
          ts: '2026-12-14T08:00:00+00:00',
          role: 'buyer',
          url: 'https://img.example/order1.jpg',
          item_id: 'item-99',
          caption: '定制参考图',
        },
      ],
      messages: [
        {
          role: 'buyer',
          text: '我要定制这款',
          ts: '2026-12-14T08:00:00+00:00',
          msg_id: 'm1',
          item_id: 'item-99',
          image_urls: ['https://img.example/order1.jpg'],
        },
      ],
    });

    renderPage();
    await screen.findByText('buyer-9');

    await userEvent.type(screen.getByRole('searchbox', { name: '搜索客户档案' }), '小王');
    await waitFor(() =>
      expect(learningApi.listProfiles).toHaveBeenLastCalledWith('小王', expect.any(AbortSignal)),
    );

    await userEvent.click(screen.getByRole('button', { name: '查看记录' }));
    expect(await screen.findByText('我要定制这款')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('tab', { name: '关联商品 (1)' }));
    expect(await screen.findByText('定制刻字钱包')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('tab', { name: '订单/定制 (1)' }));
    expect(await screen.findByText('定制刻字并上传参考图')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('tab', { name: '全部图片 (1)' }));
    await userEvent.click(await screen.findByAltText('定制参考图'));
    expect(await screen.findByRole('dialog', { name: '图片预览' })).toBeInTheDocument();
  });
});
