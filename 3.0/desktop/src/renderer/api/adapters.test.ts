import { afterEach, describe, expect, it, vi } from 'vitest';
import { getAdapterSchemas, getSessionTraces, listAdapters, toggleAdapter } from './adapters';

describe('adapters API client', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('calls the four FastAPI control-plane routes with expected paths and methods', async () => {
    const fetchSpy = vi
      .spyOn(globalThis, 'fetch')
      .mockImplementation(() => Promise.resolve(new Response(JSON.stringify({ ok: true }))));

    await getAdapterSchemas();
    expect(fetchSpy).toHaveBeenLastCalledWith('/api/adapters/schemas', expect.objectContaining({ method: 'GET' }));

    await listAdapters();
    expect(fetchSpy).toHaveBeenLastCalledWith('/api/adapters', expect.objectContaining({ method: 'GET' }));

    await toggleAdapter('xianyu_default', { enabled: false });
    expect(fetchSpy).toHaveBeenLastCalledWith(
      '/api/adapters/xianyu_default/toggle',
      expect.objectContaining({
        method: 'POST',
        body: JSON.stringify({ enabled: false }),
      }),
    );

    await getSessionTraces('xianyu_default:buyer:b-1', 10);
    expect(fetchSpy).toHaveBeenLastCalledWith(
      '/api/sessions/xianyu_default%3Abuyer%3Ab-1/traces?limit=10',
      expect.objectContaining({ method: 'GET' }),
    );
  });
});
