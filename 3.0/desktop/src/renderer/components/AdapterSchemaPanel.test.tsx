import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import AdapterSchemaPanel from './AdapterSchemaPanel';

describe('AdapterSchemaPanel', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('renders schemas, marks secrets as safeStorage-managed, hides toggle for unconfigured adapters, and toggles running adapters', async () => {
    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation((input, init) => {
      const url = String(input);
      if (url === '/api/adapters' && init?.method === 'GET') {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              count: 2,
              adapters: [
                {
                  instance_id: 'xianyu_default',
                  channel: 'xianyu',
                  running: true,
                  healthy: true,
                  detail: 'backend=mock',
                },
                {
                  instance_id: 'qq_default',
                  channel: 'qq',
                  running: false,
                  healthy: false,
                  detail: 'not_configured',
                },
              ],
            }),
          ),
        );
      }
      if (url === '/api/adapters/schemas') {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              schemas: {
                xianyu_default: [
                  {
                    key: 'XIANYU_COOKIE',
                    label: '闲鱼 Cookie',
                    field_type: 'string',
                    default: null,
                    required: false,
                    is_secret: true,
                    description: '仅走 safeStorage',
                    options: [],
                  },
                ],
                qq_default: [],
              },
            }),
          ),
        );
      }
      if (url === '/api/adapters/xianyu_default/toggle' && init?.method === 'POST') {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              instance_id: 'xianyu_default',
              channel: 'xianyu',
              running: false,
              healthy: false,
              detail: 'backend=mock',
            }),
          ),
        );
      }
      return Promise.reject(new Error(`Unexpected url: ${url}`));
    });

    const user = userEvent.setup();
    render(<AdapterSchemaPanel />);

    expect(await screen.findByText('xianyu_default')).toBeInTheDocument();
    expect(screen.getByText('密钥 · safeStorage')).toBeInTheDocument();
    expect(screen.getByText('未配置')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: '停止' }));
    await waitFor(() => {
      expect(fetchSpy).toHaveBeenCalledWith(
        '/api/adapters/xianyu_default/toggle',
        expect.objectContaining({ method: 'POST', body: JSON.stringify({ enabled: false }) }),
      );
    });
    expect(await screen.findByRole('button', { name: '启动' })).toBeInTheDocument();
  });
});
