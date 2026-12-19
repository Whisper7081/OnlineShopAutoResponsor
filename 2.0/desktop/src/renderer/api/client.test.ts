import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { buildUrl, request } from './client';
import { ApiError, ipcErrorMessage, toUserMessage } from './errors';

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

describe('buildUrl', () => {
  it('跳过空值并编码参数', () => {
    expect(buildUrl('/api/audit', { limit: 50, event: '', buyer_id: undefined, x: 'a b' })).toBe(
      '/api/audit?limit=50&x=a+b',
    );
    expect(buildUrl('/healthz')).toBe('/healthz');
  });
});

describe('request', () => {
  const fetchMock = vi.fn<typeof fetch>();

  beforeEach(() => {
    vi.stubGlobal('fetch', fetchMock);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.useRealTimers();
    fetchMock.mockReset();
  });

  it('GET 返回 JSON', async () => {
    fetchMock.mockResolvedValue(jsonResponse({ count: 0, sessions: [] }));
    await expect(request('/api/sessions', { query: { limit: 10 } })).resolves.toEqual({
      count: 0,
      sessions: [],
    });
    expect(fetchMock.mock.calls[0][0]).toBe('/api/sessions?limit=10');
  });

  it('POST 以 JSON 发送请求体', async () => {
    fetchMock.mockResolvedValue(jsonResponse({ ok: true }));
    await request('/api/x', { method: 'POST', body: { actor: 'desktop' } });
    const init = fetchMock.mock.calls[0][1];
    expect(init?.method).toBe('POST');
    expect(init?.body).toBe('{"actor":"desktop"}');
    expect(init?.headers).toEqual({ 'Content-Type': 'application/json' });
  });

  it('409 映射为可读文案且不透出后端 detail', async () => {
    fetchMock.mockResolvedValue(jsonResponse({ detail: 'SessionTransitionError: raw' }, 409));
    const error = await request('/api/x').catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).status).toBe(409);
    expect(toUserMessage(error)).toBe('该会话当前状态不允许此操作');
    expect(toUserMessage(error)).not.toContain('SessionTransitionError');
  });

  it('网络失败 → 无法连接本地服务', async () => {
    fetchMock.mockRejectedValue(new TypeError('Failed to fetch'));
    const error = await request('/api/x').catch((e: unknown) => e);
    expect((error as ApiError).kind).toBe('network');
    expect(toUserMessage(error)).toBe('无法连接本地服务，请确认后端已启动');
  });

  it('超时 → timeout', async () => {
    vi.useFakeTimers();
    fetchMock.mockImplementation(
      (_url, init) =>
        new Promise((_resolve, reject) => {
          init?.signal?.addEventListener('abort', () => reject(new DOMException('aborted')));
        }),
    );
    const pending = request('/api/x', { timeoutMs: 1000 }).catch((e: unknown) => e);
    await vi.advanceTimersByTimeAsync(1000);
    const error = await pending;
    expect((error as ApiError).kind).toBe('timeout');
    expect(toUserMessage(error)).toBe('请求超时，请稍后重试');
  });

  it('外部取消 → aborted', async () => {
    fetchMock.mockImplementation(
      (_url, init) =>
        new Promise((_resolve, reject) => {
          init?.signal?.addEventListener('abort', () => reject(new DOMException('aborted')));
        }),
    );
    const controller = new AbortController();
    const pending = request('/api/x', { signal: controller.signal }).catch((e: unknown) => e);
    controller.abort();
    expect(((await pending) as ApiError).kind).toBe('aborted');
  });

  it('非 JSON 响应 → parse', async () => {
    fetchMock.mockResolvedValue(new Response('<html>', { status: 200 }));
    const error = await request('/api/x').catch((e: unknown) => e);
    expect((error as ApiError).kind).toBe('parse');
  });
});

describe('错误文案映射', () => {
  it.each([
    [401, '鉴权失败，请检查凭据或重新验证'],
    [403, '无权限执行此操作'],
    [404, '未找到该资源'],
    [422, '请求参数不合法，请检查后重试'],
    [502, '无法连接本地服务，请确认后端已启动'],
    [500, '本地服务出错，请查看后端日志'],
    [418, '请求失败，请稍后重试'],
  ])('%i', (status, text) => {
    expect(new ApiError('http', status).message).toBe(text);
  });

  it('未知错误使用通用文案', () => {
    expect(toUserMessage(new Error('C:\\secret\\path stack'))).toBe('操作失败，请稍后重试');
  });

  it('IPC 错误码映射', () => {
    expect(ipcErrorMessage('log_unavailable')).toBe('暂无后端日志可打开');
  });
});
