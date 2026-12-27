import type { ProviderModelsResult } from '../shared/config';

export type ProviderModelsFetch = (input: string, init: RequestInit) => Promise<Response>;

export interface ProviderModelsParams {
  baseUrl: string;
  apiKey: string;
  apiKeyEnv?: string;
}

/** 本地开发可显式使用回环 HTTP；其他地址必须 HTTPS，避免已保存密钥明文外泄。 */
export function isSecureEndpoint(url: URL): boolean {
  if (url.protocol === 'https:') return true;
  if (url.protocol !== 'http:') return false;
  const host = url.hostname.toLowerCase();
  return host === 'localhost' || host === '127.0.0.1' || host === '::1' || host === '[::1]';
}

const MAX_RESPONSE_CHARS = 2_000_000;
const MAX_MODELS = 500;
const REQUEST_TIMEOUT_MS = 15_000;

function asRecord(value: unknown): Record<string, unknown> | null {
  if (typeof value !== 'object' || value === null || Array.isArray(value)) return null;
  return value as Record<string, unknown>;
}

/**
 * 兼容常见 OpenAI 兼容 `/models` 响应：
 * - `{ data: [{ id }] }`
 * - `{ models: [{ id | name | model }] }`
 * - 顶层字符串或对象数组
 * 只提取模型标识，不保留任何鉴权信息。
 */
export function extractModelIds(payload: unknown): string[] {
  let items: unknown[] | null = null;
  if (Array.isArray(payload)) {
    items = payload;
  } else {
    const record = asRecord(payload);
    if (record) {
      if (Array.isArray(record.data)) items = record.data;
      else if (Array.isArray(record.models)) items = record.models;
    }
  }
  if (!items) return [];

  const models: string[] = [];
  const seen = new Set<string>();
  for (const item of items) {
    let raw: unknown;
    if (typeof item === 'string') {
      raw = item;
    } else {
      const record = asRecord(item);
      raw = record?.id ?? record?.name ?? record?.model;
    }
    if (typeof raw !== 'string') continue;
    const id = raw.trim();
    if (!id || seen.has(id)) continue;
    seen.add(id);
    models.push(id);
    if (models.length >= MAX_MODELS) break;
  }
  return models;
}

/**
 * 主进程直连供应商的 OpenAI 兼容 `GET {base_url}/models` 获取模型列表。
 * - API Key 只在主进程内存与请求头中使用，错误文案不回显密钥、URL 中的账号或原始响应；
 * - 仅允许 http/https，拒绝 URL 内嵌账号密码，禁止自动跟随重定向；
 * - 不写入配置、不产生审计正文；调用方负责 session token 校验。
 */
export async function fetchProviderModels(
  params: ProviderModelsParams,
  fetchImpl: ProviderModelsFetch = fetch,
): Promise<ProviderModelsResult> {
  const baseUrl = params.baseUrl.trim();
  if (!baseUrl) {
    return { ok: false, models: [], message: '请先填写 API 地址（base_url）' };
  }

  let url: URL;
  try {
    url = new URL(baseUrl);
  } catch {
    return { ok: false, models: [], message: 'API 地址格式不正确' };
  }
  if (!isSecureEndpoint(url)) {
    return { ok: false, models: [], message: 'API 地址必须使用 https://（本机回环地址例外）' };
  }
  if (url.username || url.password) {
    return { ok: false, models: [], message: 'API 地址不能包含账号或密码' };
  }

  const apiKey = params.apiKey.trim();
  if (!apiKey) {
    return {
      ok: false,
      models: [],
      message: params.apiKeyEnv?.trim()
        ? `请先填写 ${params.apiKeyEnv.trim()} 对应的 API Key，或先保存密钥后再获取`
        : '请先填写该供应商的 API Key（或先保存密钥后再获取）',
    };
  }

  // 容错：用户可能直接粘贴完整 chat/completions 或 models 地址
  let pathname = url.pathname.replace(/\/+$/, '');
  if (pathname.endsWith('/chat/completions')) {
    pathname = pathname.slice(0, -'/chat/completions'.length);
  } else if (pathname.endsWith('/models')) {
    pathname = pathname.slice(0, -'/models'.length);
  }
  url.pathname = pathname || '/';
  url.search = '';
  url.hash = '';
  const endpoint = `${url.toString().replace(/\/+$/, '')}/models`;

  let response: Response;
  try {
    response = await fetchImpl(endpoint, {
      method: 'GET',
      headers: {
        Authorization: `Bearer ${apiKey}`,
        Accept: 'application/json',
      },
      redirect: 'error',
      signal: AbortSignal.timeout(REQUEST_TIMEOUT_MS),
    });
  } catch {
    return {
      ok: false,
      models: [],
      message: '无法连接模型服务，请检查 API 地址、网络或代理设置',
    };
  }

  if (response.status === 401 || response.status === 403) {
    return { ok: false, models: [], message: 'API Key 鉴权失败，请检查密钥是否正确或已过期' };
  }
  if (response.status === 404) {
    return { ok: false, models: [], message: '该服务不支持 /models 接口，请手动填写模型名称' };
  }
  if (response.status === 429) {
    return { ok: false, models: [], message: '请求过于频繁，请稍后重试' };
  }
  if (!response.ok) {
    return { ok: false, models: [], message: `获取模型列表失败（HTTP ${response.status}）` };
  }

  let text: string;
  try {
    text = await response.text();
  } catch {
    return { ok: false, models: [], message: '读取模型列表失败，请稍后重试' };
  }
  if (text.length > MAX_RESPONSE_CHARS) {
    return { ok: false, models: [], message: '模型服务返回内容过大，请手动填写模型名称' };
  }

  let payload: unknown;
  try {
    payload = JSON.parse(text);
  } catch {
    return { ok: false, models: [], message: '模型服务返回了无法识别的响应' };
  }

  const models = extractModelIds(payload);
  if (models.length === 0) {
    return { ok: false, models: [], message: '服务返回成功，但没有找到可用模型' };
  }
  return { ok: true, models, message: `已获取 ${models.length} 个模型` };
}
