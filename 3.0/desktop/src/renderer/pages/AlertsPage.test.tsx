import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import * as alertsApi from '../api/alerts';
import * as recoveryApi from '../api/recovery';
import { useSessionsStore } from '../stores/sessionsStore';
import AlertsPage from './AlertsPage';

vi.mock('../api/alerts');
vi.mock('../api/recovery');

function renderWithRouter() {
  return render(
    <MemoryRouter initialEntries={['/alerts']}>
      <Routes>
        <Route path="/alerts" element={<AlertsPage />} />
        <Route path="/sessions" element={<div>会话监控目标页</div>} />
      </Routes>
    </MemoryRouter>,
  );
}

describe('AlertsPage', () => {
  beforeEach(() => {
    useSessionsStore.setState({ selectedId: null });
    vi.mocked(alertsApi.listAlerts).mockResolvedValue({
      count: 1,
      alerts: [
        {
          ts: '2026-12-14T10:00:00+00:00',
          kind: 'escalation',
          event: 'agent.escalated',
          buyer_id: 'buyer-42',
          msg_id: 'm1',
          summary: '买家询问改价',
          result: 'ok',
          detail: { reason: 'price_guard' },
        },
      ],
    });
    vi.mocked(recoveryApi.listRecovery).mockResolvedValue({ count: 0, jobs: [] });
  });

  it('渲染告警列表并支持按分类筛选', async () => {
    renderWithRouter();
    expect(await screen.findByText('买家询问改价')).toBeInTheDocument();
    expect(screen.getByText('reason: price_guard')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('tab', { name: '定制' }));
    await waitFor(() =>
      expect(alertsApi.listAlerts).toHaveBeenLastCalledWith(
        { kind: 'customization', includeSystem: false, limit: 100 },
        expect.any(AbortSignal),
      ),
    );
  });

  it('点击查看会话选中对应买家并跳转到 /sessions', async () => {
    renderWithRouter();
    await userEvent.click(await screen.findByRole('button', { name: '查看会话' }));
    expect(useSessionsStore.getState().selectedId).toBe('buyer-42');
    expect(await screen.findByText('会话监控目标页')).toBeInTheDocument();
  });
});
