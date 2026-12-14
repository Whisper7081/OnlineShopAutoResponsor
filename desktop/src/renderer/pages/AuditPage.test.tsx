import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import * as auditApi from '../api/audit';
import AuditPage from './AuditPage';

vi.mock('../api/audit');

describe('AuditPage', () => {
  beforeEach(() => {
    vi.mocked(auditApi.readAudit).mockResolvedValue({
      count: 3,
      entries: [
        {
          ts: '2026-12-14T10:00:00+00:00',
          event: 'session.pause',
          actor: 'desktop',
          target: 'buyer-1',
          msg_id: null,
          summary: 'manual',
          result: 'ok',
          extra: {},
        },
        {
          ts: '2026-12-14T09:00:00+00:00',
          event: 'qq.send.failed',
          actor: 'system',
          target: '',
          msg_id: 'm1',
          summary: '',
          result: 'error',
          extra: {},
        },
      ],
    });
  });

  it('默认加载 100 条并展示截断提示', async () => {
    render(<AuditPage />);
    expect(await screen.findByText('session.pause')).toBeInTheDocument();
    expect(screen.getByText('qq.send.failed')).toBeInTheDocument();
    expect(screen.getByText('共 3 条，显示最近 2 条')).toBeInTheDocument();
    expect(auditApi.readAudit).toHaveBeenCalledWith({ limit: 100 }, expect.any(AbortSignal));
  });

  it('按事件名与买家过滤', async () => {
    render(<AuditPage />);
    await screen.findByText('session.pause');
    await userEvent.type(screen.getByLabelText('事件名（精确匹配）'), ' session.pause ');
    await userEvent.type(screen.getByLabelText('买家 ID'), 'buyer-1');
    await userEvent.selectOptions(screen.getByLabelText('条数'), '500');
    await userEvent.click(screen.getByRole('button', { name: '查询' }));
    await waitFor(() =>
      expect(auditApi.readAudit).toHaveBeenLastCalledWith(
        { limit: 500, event: 'session.pause', buyerId: 'buyer-1' },
        expect.any(AbortSignal),
      ),
    );
  });
});
