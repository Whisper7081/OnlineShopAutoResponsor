import type {
  LlmTestResponse,
  ProvidersResponse,
  QqStatusResponse,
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

export function testLlmProvider(name: string): Promise<LlmTestResponse> {
  return request<LlmTestResponse>('/api/llm/test', {
    method: 'POST',
    body: { name },
    timeoutMs: 40_000,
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
