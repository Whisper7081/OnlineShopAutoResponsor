import type { ChannelStatus, XianyuLoginResponse } from '../../shared/api';
import { request } from './client';

export function getXianyuStatus(signal?: AbortSignal): Promise<ChannelStatus> {
  return request<ChannelStatus>('/api/xianyu/status', { signal });
}

/** 提交浏览器 Cookie：仅用于校验与写入系统钥匙串，不缓存不回显 */
export function submitXianyuLogin(cookie: string): Promise<XianyuLoginResponse> {
  return request<XianyuLoginResponse>('/api/xianyu/login', {
    method: 'POST',
    body: { cookie },
    timeoutMs: 20_000,
  });
}
