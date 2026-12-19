import type {
  ProvidersResponse,
  QqStatusResponse,
  WechatLogoutResponse,
  WechatStatusResponse,
  WecomStatusResponse,
} from '../../shared/api';
import { request } from './client';

export function getLlmProviders(signal?: AbortSignal): Promise<ProvidersResponse> {
  return request<ProvidersResponse>('/api/llm/providers', { signal });
}

export function switchLlmProvider(name: string): Promise<ProvidersResponse> {
  return request<ProvidersResponse>('/api/llm/switch', {
    method: 'POST',
    body: { name },
  });
}

export function getQqStatus(signal?: AbortSignal): Promise<QqStatusResponse> {
  return request<QqStatusResponse>('/api/qq/status', { signal });
}

export function getWecomStatus(signal?: AbortSignal): Promise<WecomStatusResponse> {
  return request<WecomStatusResponse>('/api/wecom/status', { signal });
}

export function getWechatStatus(signal?: AbortSignal): Promise<WechatStatusResponse> {
  return request<WechatStatusResponse>('/api/wechat/status', { signal });
}

export function logoutWechat(): Promise<WechatLogoutResponse> {
  return request<WechatLogoutResponse>('/api/wechat/logout', { method: 'POST' });
}
