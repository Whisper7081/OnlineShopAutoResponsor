import type {
  HealthResponse,
  ItemView,
  MonitorQuestionsResponse,
  RulesReloadResponse,
} from '../../shared/api';
import { request } from './client';

export function getHealth(signal?: AbortSignal): Promise<HealthResponse> {
  return request<HealthResponse>('/healthz', { signal });
}

export function reloadRules(): Promise<RulesReloadResponse> {
  return request<RulesReloadResponse>('/api/rules/reload', { method: 'POST' });
}

export function getItemInfo(itemId: string, signal?: AbortSignal): Promise<ItemView> {
  return request<ItemView>(`/api/items/${encodeURIComponent(itemId.trim())}`, { signal });
}

export function getMonitorQuestions(
  params: { days?: number; limit?: number; itemId?: string },
  signal?: AbortSignal,
): Promise<MonitorQuestionsResponse> {
  return request<MonitorQuestionsResponse>('/api/monitor/questions', {
    query: {
      days: params.days,
      limit: params.limit,
      item_id: params.itemId?.trim() || undefined,
    },
    signal,
  });
}
