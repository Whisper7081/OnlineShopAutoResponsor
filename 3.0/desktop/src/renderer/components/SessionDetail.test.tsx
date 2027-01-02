import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { SessionView } from '../../shared/api';
import * as adaptersApi from '../api/adapters';
import * as sessionsApi from '../api/sessions';
import SessionDetail from './SessionDetail';

vi.mock('../api/sessions');
vi.mock('../api/adapters');

const detail: SessionView = {
  buyer_id: 'buyer-1',
  state: 'auto',
  pause_reason: null,
  messages: ['buyer:第一条'],
};

describe('SessionDetail', () => {
  beforeEach(() => {
    vi.mocked(adaptersApi.getSessionTraces).mockResolvedValue({
      umo: 'xianyu_default:buyer:buyer-1',
      count: 0,
      traces: [],
    });
    vi.mocked(adaptersApi.getAgentTraces).mockResolvedValue({ umo: '', count: 0, traces: [] });
    vi.mocked(sessionsApi.getSession).mockResolvedValue(detail);
    vi.mocked(sessionsApi.pauseSession).mockResolvedValue(detail);
    vi.mocked(sessionsApi.resumeSession).mockResolvedValue({ ...detail, history: [] });
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it('停留在同一买家时后台轮询新消息与跨渠道暂停，且不闪烁加载态', async () => {
    vi.useFakeTimers();
    let finishSecond: (value: SessionView) => void = () => undefined;
    vi.mocked(sessionsApi.getSession)
      .mockResolvedValueOnce(detail)
      .mockImplementationOnce(
        () => new Promise<SessionView>((resolve) => (finishSecond = resolve)),
      );

    render(<SessionDetail buyerId="buyer-1" onChanged={() => undefined} />);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(0);
    });
    expect(screen.getByText('buyer:第一条')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '刷新会话详情' })).toHaveTextContent('刷新');

    await act(async () => {
      await vi.advanceTimersByTimeAsync(5000);
    });
    expect(sessionsApi.getSession).toHaveBeenCalledTimes(2);
    // 后台请求未完成时手动刷新按钮保持可用，不显示整页加载态
    const refresh = screen.getByRole('button', { name: '刷新会话详情' });
    expect(refresh).toBeEnabled();
    expect(refresh).toHaveTextContent('刷新');

    await act(async () => {
      finishSecond({
        ...detail,
        state: 'paused',
        pause_reason: 'manual',
        messages: ['buyer:第一条', 'buyer:第二条'],
      });
      await vi.advanceTimersByTimeAsync(0);
    });
    expect(screen.getByText('buyer:第二条')).toBeInTheDocument();
    expect(screen.getByText('暂停原因：manual')).toBeInTheDocument();
  });

  it('切换买家后旧买家晚到的响应不会覆盖当前详情', async () => {
    let finishOld: (value: SessionView) => void = () => undefined;
    vi.mocked(sessionsApi.getSession).mockImplementation((buyerId) => {
      if (buyerId === 'buyer-1') {
        return new Promise<SessionView>((resolve) => (finishOld = resolve));
      }
      return Promise.resolve({
        buyer_id: 'buyer-2',
        state: 'auto' as const,
        pause_reason: null,
        messages: ['buyer:新买家消息'],
      });
    });

    const { rerender } = render(<SessionDetail buyerId="buyer-1" onChanged={() => undefined} />);
    rerender(<SessionDetail buyerId="buyer-2" onChanged={() => undefined} />);
    expect(await screen.findByText('buyer:新买家消息')).toBeInTheDocument();

    await act(async () => {
      finishOld({ ...detail, messages: ['buyer:旧买家消息'] });
      await Promise.resolve();
    });
    expect(screen.queryByText('buyer:旧买家消息')).not.toBeInTheDocument();
    expect(screen.getByText('buyer:新买家消息')).toBeInTheDocument();
  });

  it('手动刷新发起新请求并显示加载态', async () => {
    let finish: (value: SessionView) => void = () => undefined;
    vi.mocked(sessionsApi.getSession)
      .mockResolvedValueOnce(detail)
      .mockImplementationOnce(() => new Promise<SessionView>((resolve) => (finish = resolve)));

    render(<SessionDetail buyerId="buyer-1" onChanged={() => undefined} />);
    expect(await screen.findByText('buyer:第一条')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: '刷新会话详情' }));
    expect(await screen.findByRole('button', { name: '刷新会话详情' })).toHaveTextContent(
      '加载中…',
    );
    finish({ ...detail, messages: ['buyer:手动刷新后'] });
    expect(await screen.findByText('buyer:手动刷新后')).toBeInTheDocument();
  });
});
