import type { ChannelStatus, XianyuLogoutResponse } from '../../shared/api';
import { request } from './client';

export function getXianyuStatus(signal?: AbortSignal): Promise<ChannelStatus> {
  return request<ChannelStatus>('/api/xianyu/status', { signal });
}

/** 主动登出：删除本机钥匙串中保存的闲鱼 Cookie（不触达闲鱼服务端） */
export function logoutXianyu(): Promise<XianyuLogoutResponse> {
  return request<XianyuLogoutResponse>('/api/xianyu/logout', { method: 'POST' });
}
