import type {
  ChannelStatus,
  XianyuLoginResponse,
  XianyuLogoutResponse,
} from '../../shared/api';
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

/** 主动登出：删除本机钥匙串中保存的闲鱼 Cookie（不触达闲鱼服务端） */
export function logoutXianyu(): Promise<XianyuLogoutResponse> {
  return request<XianyuLogoutResponse>('/api/xianyu/logout', { method: 'POST' });
}
