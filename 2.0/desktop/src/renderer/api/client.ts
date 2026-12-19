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

  let response: Response;
  try {
    response = await fetch(buildUrl(path, query), {
      method,
      headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: controller.signal,
    });
  } catch {
    if (timedOut) throw new ApiError('timeout');
    if (signal?.aborted) throw new ApiError('aborted');
    throw new ApiError('network');
  } finally {
    clearTimeout(timer);
    signal?.removeEventListener('abort', onExternalAbort);
  }

  if (!response.ok) {
    // 只按状态码映射文案，不展示也不解析后端 detail 做业务判断（AGENTS.md §9）
    throw new ApiError('http', response.status);
  }
  try {
    return (await response.json()) as T;
  } catch {
    throw new ApiError('parse', response.status);
  }
}
