import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  getAdapterSchemas,
  getAgentTraces,
  getSessionTraces,
  listAdapters,
  listMcpTools,
  listPersonas,
  listPlugins,
  listSchedulerJobs,
  simulateInbound,
  toggleAdapter,
  togglePlugin,
  toggleSchedulerJob,
} from './adapters';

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

  it('calls MCP, persona, plugin and scheduler endpoints', async () => {
    const fetchSpy = vi
      .spyOn(globalThis, 'fetch')
      .mockImplementation(() => Promise.resolve(new Response(JSON.stringify({ ok: true }))));

    await listMcpTools();
    expect(fetchSpy).toHaveBeenLastCalledWith('/api/mcp/tools', expect.objectContaining({ method: 'GET' }));

    await listPersonas();
    expect(fetchSpy).toHaveBeenLastCalledWith('/api/personas', expect.objectContaining({ method: 'GET' }));

    await listPlugins();
    expect(fetchSpy).toHaveBeenLastCalledWith('/api/plugins', expect.objectContaining({ method: 'GET' }));

    await togglePlugin('blocker', { enabled: false });
    expect(fetchSpy).toHaveBeenLastCalledWith(
      '/api/plugins/blocker/toggle',
      expect.objectContaining({
        method: 'POST',
        body: JSON.stringify({ enabled: false }),
      }),
    );

    await listSchedulerJobs();
    expect(fetchSpy).toHaveBeenLastCalledWith('/api/scheduler/jobs', expect.objectContaining({ method: 'GET' }));

    await toggleSchedulerJob('daily_check', { enabled: true });
    expect(fetchSpy).toHaveBeenLastCalledWith(
      '/api/scheduler/jobs/daily_check/toggle',
      expect.objectContaining({
        method: 'POST',
        body: JSON.stringify({ enabled: true }),
      }),
    );
  });

  it('calls the global trace and mock sandbox endpoints', async () => {
    const fetchSpy = vi
      .spyOn(globalThis, 'fetch')
      .mockImplementation(() => Promise.resolve(new Response(JSON.stringify({ ok: true }))));

    await getAgentTraces(50, 'xianyu_default:buyer:debug_buyer_1');
    expect(fetchSpy).toHaveBeenLastCalledWith(
      '/api/agent/traces?limit=50&umo=xianyu_default%3Abuyer%3Adebug_buyer_1',
      expect.objectContaining({ method: 'GET' }),
    );

    await getAgentTraces(50);
    expect(fetchSpy).toHaveBeenLastCalledWith(
      '/api/agent/traces?limit=50',
      expect.objectContaining({ method: 'GET' }),
    );

    const payload = {
      msg_id: 'sim-1',
      buyer_id: 'debug_buyer_1',
      text: '有现货吗',
      image_urls: ['https://example.com/a.jpg'],
    };
    await simulateInbound(payload);
    expect(fetchSpy).toHaveBeenLastCalledWith(
      '/api/simulate/inbound',
      expect.objectContaining({
        method: 'POST',
        body: JSON.stringify(payload),
      }),
    );
  });
});
