import { ApiError } from './errors';

export type QueryValue = string | number | boolean | null | undefined;

export interface RequestOptions {
  method?: 'GET' | 'POST' | 'PUT' | 'DELETE';
  query?: Record<string, QueryValue>;
  body?: unknown;
  timeoutMs?: number;
  signal?: AbortSignal;
}

export const DEFAULT_TIMEOUT_MS = 10_000;

/**
 * 后端地址：渲染进程只发同源相对路径。开发态由 Vite 代理、生产态由主进程 app:// 协议
 * 转发到本地后端（端口来自主进程配置），因此这里不硬编码任何后端地址（AGENTS.md §11.4）。
 */
let baseUrl = '';

export function setBaseUrl(url: string): void {
  baseUrl = url.replace(/\/+$/, '');
}

export function buildUrl(path: string, query?: Record<string, QueryValue>): string {
  const params = new URLSearchParams();
  if (query) {
    for (const [key, value] of Object.entries(query)) {
      if (value === undefined || value === null || value === '') continue;
      params.set(key, String(value));
    }
  }
  const search = params.toString();
  return `${baseUrl}${path}${search ? `?${search}` : ''}`;
}

export function resolveMediaUrl(url: string): string {
  if (url.startsWith('/api/')) return buildUrl(url);
  return url;
}

/** 让任一步（取响应头、读响应体）都能被同一个取消信号立即中断，且清理监听。 */
function withAbort<T>(promise: Promise<T>, signal: AbortSignal, error: () => ApiError): Promise<T> {
  if (signal.aborted) {
    void promise.catch(() => undefined);
    return Promise.reject(error());
  }
  return new Promise<T>((resolve, reject) => {
    const onAbort = (): void => reject(error());
    signal.addEventListener('abort', onAbort, { once: true });
    promise.then(
      (value) => {
        signal.removeEventListener('abort', onAbort);
        resolve(value);
      },
      (reason: unknown) => {
        signal.removeEventListener('abort', onAbort);
        reject(reason);
      },
    );
  });
}

/** 所有后端请求的唯一入口：统一超时、错误映射（AGENTS.md §5.2 / §11.4） */
export async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const { method = 'GET', query, body, timeoutMs = DEFAULT_TIMEOUT_MS, signal } = options;
  const controller = new AbortController();
  let timedOut = false;
  const timer = setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, timeoutMs);
  const onExternalAbort = (): void => controller.abort();
  if (signal) {
    if (signal.aborted) controller.abort();
    else signal.addEventListener('abort', onExternalAbort, { once: true });
  }

  try {
    const aborted = (): ApiError => new ApiError(timedOut ? 'timeout' : 'aborted');
    if (controller.signal.aborted) throw aborted();
    const response = await withAbort(
      fetch(buildUrl(path, query), {
        method,
        headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
        body: body === undefined ? undefined : JSON.stringify(body),
        signal: controller.signal,
      }),
      controller.signal,
      aborted,
    );
    if (!response.ok) {
      let code: string | null = null;
      try {
        const body = (await withAbort(
          response.json() as Promise<{ code?: unknown }>,
          controller.signal,
          aborted,
        )) as { code?: unknown };
        code = typeof body.code === 'string' ? body.code : null;
      } catch (error) {
        if (controller.signal.aborted) throw aborted();
        // 错误体解析失败不影响按状态码映射文案。
        if (error instanceof ApiError) throw error;
      }
      throw new ApiError('http', response.status, code);
    }
    let result: T;
    try {
      result = await withAbort(response.json() as Promise<T>, controller.signal, aborted);
    } catch (error) {
      if (controller.signal.aborted) throw aborted();
      if (error instanceof ApiError) throw error;
      throw new ApiError('parse', response.status);
    }
    if (controller.signal.aborted) throw aborted();
    return result;
  } catch (error) {
    if (timedOut) throw new ApiError('timeout');
    if (signal?.aborted) throw new ApiError('aborted');
    if (error instanceof ApiError) throw error;
    throw new ApiError('network');
  } finally {
    clearTimeout(timer);
    signal?.removeEventListener('abort', onExternalAbort);
  }
}
