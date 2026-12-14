import { render, screen, within } from '@testing-library/react';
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
});
