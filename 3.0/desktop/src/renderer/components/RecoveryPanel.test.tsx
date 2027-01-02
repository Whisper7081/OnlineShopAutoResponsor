import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { RecoveryJob } from '../../shared/api';
import * as recoveryApi from '../api/recovery';
import { ApiError } from '../api/errors';
import { useSessionsStore } from '../stores/sessionsStore';
import RecoveryPanel from './RecoveryPanel';

vi.mock('../api/recovery');

const textJob: RecoveryJob = {
  id: 'job-text',
  buyer_id: 'buyer-1',
  kind: 'text',
  part: '0',
  state: 'unknown',
  attempts: 0,
  updated_at: '2027-01-02T10:00:00+00:00',
  reason: 'send_unconfirmed',
};

const noticeJob: RecoveryJob = {
  id: 'job-notice',
  buyer_id: 'buyer-2',
  kind: 'notice',
  part: 'escalation',
  state: 'pending',
  attempts: 1,
  updated_at: '2027-01-02T10:01:00+00:00',
  reason: 'notification_unconfirmed',
};

function renderPanel() {
  return render(
    <MemoryRouter initialEntries={['/alerts']}>
      <Routes>
        <Route path="/alerts" element={<RecoveryPanel />} />
        <Route path="/sessions" element={<div>会话监控目标页</div>} />
      </Routes>
    </MemoryRouter>,
  );
}

describe('RecoveryPanel', () => {
  beforeEach(() => {
    useSessionsStore.setState({ selectedId: null });
    vi.mocked(recoveryApi.listRecovery).mockResolvedValue({
      count: 2,
      jobs: [textJob, noticeJob],
    });
    vi.mocked(recoveryApi.resolveRecovery).mockResolvedValue({
      ...textJob,
      state: 'resolved',
      reason: 'confirmed',
    });
    vi.mocked(recoveryApi.retryNotification).mockResolvedValue({
      ...noticeJob,
      state: 'confirmed',
      attempts: 2,
      reason: '',
    });
  });

  it('展示失败投递和未送达通知的待核对状态与原因', async () => {
    renderPanel();
    expect(
      await screen.findByText(/buyer-1 · 文本投递 · 结果待核对 · 发送结果未知/),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/buyer-2 · 运营通知 · 等待处理 · 运营通知未确认 · 已尝试 1\/3 次/),
    ).toBeInTheDocument();
    expect(screen.getByText('待核对与通知补偿（2）')).toBeInTheDocument();
  });

  it('补发未确认通知并刷新台账', async () => {
    renderPanel();
    await userEvent.click(await screen.findByRole('button', { name: '补发通知' }));
    await waitFor(() => expect(recoveryApi.retryNotification).toHaveBeenCalledWith('job-notice'));
    await waitFor(() => expect(recoveryApi.listRecovery).toHaveBeenCalledTimes(2));
  });

  it('核实送达需二次确认并记录核对结果', async () => {
    renderPanel();
    const buttons = await screen.findAllByRole('button', { name: '已核实送达' });
    await userEvent.click(buttons[0]);
    expect(recoveryApi.resolveRecovery).not.toHaveBeenCalled();
    const dialog = screen.getByRole('dialog');
    await userEvent.click(within(dialog).getByRole('button', { name: '确认记录' }));
    await waitFor(() =>
      expect(recoveryApi.resolveRecovery).toHaveBeenCalledWith('job-text', 'confirmed'),
    );
    await waitFor(() => expect(recoveryApi.listRecovery).toHaveBeenCalledTimes(2));
  });

  it('处理中的任务禁用核对与补发', async () => {
    vi.mocked(recoveryApi.listRecovery).mockResolvedValue({
      count: 1,
      jobs: [{ ...noticeJob, state: 'sending' }],
    });
    renderPanel();
    await screen.findByText(/运营通知 · 处理中/);
    expect(screen.queryByRole('button', { name: '补发通知' })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: '已核实送达' })).toBeDisabled();
    expect(screen.getByRole('button', { name: '转为人工处理' })).toBeDisabled();
  });

  it('可从待核对任务直接跳转到对应会话', async () => {
    renderPanel();
    const buttons = await screen.findAllByRole('button', { name: '查看会话' });
    await userEvent.click(buttons[0]);
    expect(useSessionsStore.getState().selectedId).toBe('buyer-1');
    expect(await screen.findByText('会话监控目标页')).toBeInTheDocument();
  });

  it('读取失败时显示可读提示', async () => {
    vi.mocked(recoveryApi.listRecovery).mockRejectedValue(new ApiError('network'));
    renderPanel();
    expect(await screen.findByRole('alert')).toHaveTextContent('无法连接本地服务');
  });
});
