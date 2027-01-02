import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { ResumeResponse, SessionsResponse, SessionView } from '../../shared/api';
import { ApiError } from '../api/errors';
import * as sessionsApi from '../api/sessions';
import Toaster from '../components/Toaster';
import { useSessionsStore } from '../stores/sessionsStore';
import { useToastStore } from '../stores/toastStore';
import SessionsPage from './SessionsPage';

vi.mock('../api/sessions');

const list: SessionsResponse = {
  count: 2,
  sessions: [
    {
      buyer_id: 'buyer-1',
      state: 'auto',
      pause_reason: null,
      updated_at: '2026-12-14T10:00:00+00:00',
      message_count: 3,
      last_message: '在吗',
    },
    {
      buyer_id: 'buyer-2',
      state: 'paused',
      pause_reason: 'manual',
      updated_at: '2026-12-14T09:00:00+00:00',
      message_count: 1,
      last_message: null,
    },
  ],
};

const detail: SessionView = {
  buyer_id: 'buyer-1',
  state: 'auto',
  pause_reason: null,
  messages: ['buyer:在吗', 'agent:在的'],
};

function renderPage() {
  return render(
    <>
      <SessionsPage />
      <Toaster />
    </>,
  );
}

describe('SessionsPage', () => {
  beforeEach(() => {
    useSessionsStore.setState({
      filter: 'all',
      items: [],
      total: 0,
      loaded: false,
      selectedId: null,
    });
    useToastStore.setState({ toasts: [] });
    vi.mocked(sessionsApi.listSessions).mockResolvedValue(list);
    vi.mocked(sessionsApi.getSession).mockResolvedValue(detail);
  });

  it('部分同步成功时分别展示消息和失败会话数', async () => {
    vi.mocked(sessionsApi.syncConversations).mockResolvedValue({ count: 7, failed: 2 });
    renderPage();
    await userEvent.click(await screen.findByRole('button', { name: '只读同步闲鱼会话' }));
    expect(
      await screen.findByText('新增 7 条历史消息，2 个会话未同步，可重试'),
    ).toBeInTheDocument();
  });

  it('只读同步历史后刷新会话', async () => {
    vi.mocked(sessionsApi.syncConversations).mockResolvedValue({ count: 2 });
    renderPage();
    await userEvent.click(await screen.findByRole('button', { name: '只读同步闲鱼会话' }));
    expect(await screen.findByText('新增 2 条历史消息，未触发回复')).toBeInTheDocument();
    expect(sessionsApi.listSessions).toHaveBeenCalledTimes(2);
  });

  it('渲染会话列表与后端返回的状态', async () => {
    renderPage();
    expect(await screen.findByText('buyer-1')).toBeInTheDocument();
    expect(screen.getByText('buyer-2')).toBeInTheDocument();
    expect(screen.getByText('共 2 个会话（每 5 秒刷新）')).toBeInTheDocument();
    const rows = screen.getAllByRole('row');
    expect(within(rows[1]).getByText('自动回复')).toBeInTheDocument();
    expect(within(rows[2]).getByText('已暂停')).toBeInTheDocument();
  });

  it('切换筛选时按 state 请求', async () => {
    renderPage();
    await screen.findByText('buyer-1');
    await userEvent.click(screen.getByRole('tab', { name: '已暂停' }));
    await waitFor(() =>
      expect(sessionsApi.listSessions).toHaveBeenLastCalledWith(
        { state: 'paused', limit: 100 },
        expect.any(AbortSignal),
      ),
    );
  });

  it('点击会话展示详情消息', async () => {
    renderPage();
    await userEvent.click(await screen.findByText('buyer-1'));
    expect(await screen.findByText('agent:在的')).toBeInTheDocument();
    expect(sessionsApi.getSession).toHaveBeenCalledWith('buyer-1', expect.any(AbortSignal));
  });

  it('暂停需要二次确认，请求期间显示处理中', async () => {
    let resolvePause: (value: SessionView) => void = () => undefined;
    vi.mocked(sessionsApi.pauseSession).mockImplementation(
      () => new Promise((resolve) => (resolvePause = resolve)),
    );
    renderPage();
    await userEvent.click(await screen.findByText('buyer-1'));
    await screen.findByText('agent:在的');

    await userEvent.click(screen.getByRole('button', { name: '暂停自动回复' }));
    expect(sessionsApi.pauseSession).not.toHaveBeenCalled();
    const dialog = screen.getByRole('dialog');
    await userEvent.click(within(dialog).getByRole('button', { name: '确认暂停' }));

    expect(sessionsApi.pauseSession).toHaveBeenCalledWith('buyer-1', {
      actor: 'desktop',
      reason: 'manual',
    });
    expect(within(dialog).getByRole('button', { name: '处理中…' })).toBeDisabled();

    resolvePause({ ...detail, state: 'paused', pause_reason: 'manual' });
    expect(await screen.findByText('已暂停自动回复，后续消息只记录不回复')).toBeInTheDocument();
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('取消确认不发请求', async () => {
    renderPage();
    await userEvent.click(await screen.findByText('buyer-1'));
    await userEvent.click(screen.getByRole('button', { name: '恢复自动回复' }));
    await userEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: '取消' }));
    expect(sessionsApi.resumeSession).not.toHaveBeenCalled();
  });

  it('恢复成功提示加载的历史条数', async () => {
    const resumed: ResumeResponse = { ...detail, history: ['buyer:a', 'buyer:b'] };
    vi.mocked(sessionsApi.resumeSession).mockResolvedValue(resumed);
    renderPage();
    await userEvent.click(await screen.findByText('buyer-1'));
    await userEvent.click(screen.getByRole('button', { name: '恢复自动回复' }));
    await userEvent.click(
      within(screen.getByRole('dialog')).getByRole('button', { name: '确认恢复' }),
    );
    expect(
      await screen.findByText('已恢复自动回复，已加载暂停期间的 2 条历史'),
    ).toBeInTheDocument();
  });

  it('后端 409 时提示状态不允许', async () => {
    vi.mocked(sessionsApi.resumeSession).mockRejectedValue(new ApiError('http', 409));
    renderPage();
    await userEvent.click(await screen.findByText('buyer-1'));
    await userEvent.click(screen.getByRole('button', { name: '恢复自动回复' }));
    await userEvent.click(
      within(screen.getByRole('dialog')).getByRole('button', { name: '确认恢复' }),
    );
    expect(await screen.findByRole('alert')).toHaveTextContent('该会话当前状态不允许此操作');
  });

  it('后端不可达时提示无法连接本地服务', async () => {
    vi.mocked(sessionsApi.listSessions).mockRejectedValue(new ApiError('network'));
    renderPage();
    expect(await screen.findByRole('alert')).toHaveTextContent('无法连接本地服务');
  });

  it('支持按昵称/关键词搜索并展示富消息图片预览', async () => {
    vi.mocked(sessionsApi.getSession).mockResolvedValue({
      buyer_id: 'buyer-1',
      buyer_nick: '张三',
      item_ids: ['item-10'],
      state: 'auto',
      pause_reason: null,
      messages: ['buyer:看下实物'],
      rich_messages: [
        {
          role: 'buyer',
          text: '看下实物',
          ts: '2026-12-16T10:00:00+00:00',
          msg_id: 'm1',
          item_id: 'item-10',
          image_urls: ['https://img.example/p1.jpg'],
        },
      ],
    });
    renderPage();
    await screen.findByText('buyer-1');

    await userEvent.type(screen.getByRole('searchbox', { name: '搜索会话' }), '张三');
    await waitFor(() =>
      expect(sessionsApi.listSessions).toHaveBeenLastCalledWith(
        { state: undefined, q: '张三', limit: 100 },
        expect.any(AbortSignal),
      ),
    );

    await userEvent.click(screen.getByText('buyer-1'));
    expect(await screen.findByText('商品 item-10')).toBeInTheDocument();
    await userEvent.click(screen.getByAltText('消息图片 1'));
    expect(await screen.findByRole('dialog', { name: '图片预览' })).toBeInTheDocument();
  });

  it('搜索输入防抖：连续输入只在停顿后发起一次查询', async () => {
    renderPage();
    await screen.findByText('buyer-1');
    const before = vi.mocked(sessionsApi.listSessions).mock.calls.length;
    await userEvent.type(screen.getByRole('searchbox', { name: '搜索会话' }), '张三');
    await waitFor(
      () =>
        expect(sessionsApi.listSessions).toHaveBeenLastCalledWith(
          { state: undefined, q: '张三', limit: 100 },
          expect.any(AbortSignal),
        ),
      { timeout: 2000 },
    );
    expect(vi.mocked(sessionsApi.listSessions).mock.calls.length).toBe(before + 1);
  });
});
