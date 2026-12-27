import type { TestQqResult } from '../shared/config';
import { isSecureEndpoint } from './providerModels';

const DEFAULT_QQ_TOKEN_URL = 'https://bots.qq.com/app/getAppAccessToken';

/**
 * 主进程直连 QQ 开放平台鉴权接口测试连通性（AGENTS.md §6 / §11.6）：
 * - 不经 Python 后端；
 * - AppSecret 不出主进程，错误文案不回显密钥或原始堆栈。
 */
export async function testQqConnection(
  params: { appId: string; secret: string; tokenUrl?: string },
  fetchImpl: typeof fetch = fetch,
): Promise<TestQqResult> {
  const appId = params.appId.trim();
  const secret = params.secret.trim();
  const tokenUrl = (params.tokenUrl ?? '').trim() || DEFAULT_QQ_TOKEN_URL;

  if (!appId || !secret) {
    return { connected: false, message: '请先填写 QQ Bot AppID 与 AppSecret' };
  }

  let parsed: URL;
  try {
    parsed = new URL(tokenUrl);
    if (!isSecureEndpoint(parsed)) {
      return { connected: false, message: 'QQ 鉴权地址必须使用 https://（本机回环地址例外）' };
    }
  } catch {
    return { connected: false, message: 'QQ 鉴权地址格式不正确' };
  }

  let response: Response;
  try {
    response = await fetchImpl(parsed.toString(), {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ appId, clientSecret: secret }),
      signal: AbortSignal.timeout(8000),
    });
  } catch {
    return { connected: false, message: '无法连接 QQ 开放平台，请检查网络或代理设置' };
  }

  if (response.status === 401 || response.status === 403) {
    return { connected: false, message: 'AppID 或 AppSecret 鉴权失败，请核对后重试' };
  }
  if (!response.ok) {
    return { connected: false, message: 'QQ 开放平台返回异常，请稍后重试' };
  }

  try {
    const body = (await response.json()) as Record<string, unknown>;
    if (typeof body.access_token === 'string' && body.access_token.length > 0) {
      return { connected: true, message: '连接正常' };
    }
    return { connected: false, message: '鉴权失败，请核对 AppID 与 AppSecret' };
  } catch {
    return { connected: false, message: 'QQ 开放平台返回了无法识别的响应' };
  }
}
