import type {
  SyncResult,
  DashboardResponse,
  DeleteItemImageResponse,
  HealthResponse,
  ItemImageView,
  ItemKnowledgeDetail,
  ItemKnowledgeListResponse,
  ItemView,
  MonitorQuestionsResponse,
  RulesReloadResponse,
  SaveItemKnowledgePayload,
  UploadItemImagePayload,
} from '../../shared/api';
import { buildUrl, request } from './client';

export function getHealth(signal?: AbortSignal): Promise<HealthResponse> {
  return request<HealthResponse>('/healthz', { signal });
}

export function reloadRules(): Promise<RulesReloadResponse> {
  return request<RulesReloadResponse>('/api/rules/reload', { method: 'POST' });
}

export function getItemInfo(itemId: string, signal?: AbortSignal): Promise<ItemView> {
  return request<ItemView>(`/api/items/${encodeURIComponent(itemId.trim())}`, { signal });
}

export function listItemKnowledge(signal?: AbortSignal): Promise<ItemKnowledgeListResponse> {
  return request<ItemKnowledgeListResponse>('/api/items', { signal });
}

export function getItemKnowledge(
  itemId: string,
  signal?: AbortSignal,
): Promise<ItemKnowledgeDetail> {
  return request<ItemKnowledgeDetail>(
    `/api/items/${encodeURIComponent(itemId.trim())}/knowledge`,
    { signal },
  );
}

export function syncItemSnapshot(itemId: string): Promise<ItemKnowledgeDetail> {
  return request<ItemKnowledgeDetail>(`/api/items/${encodeURIComponent(itemId.trim())}/sync`, {
    method: 'POST',
  });
}

export function saveItemKnowledge(
  itemId: string,
  payload: SaveItemKnowledgePayload,
): Promise<ItemKnowledgeDetail> {
  return request<ItemKnowledgeDetail>(
    `/api/items/${encodeURIComponent(itemId.trim())}/knowledge`,
    { method: 'PUT', body: payload },
  );
}

export function uploadItemImage(
  itemId: string,
  payload: UploadItemImagePayload,
): Promise<ItemImageView> {
  return request<ItemImageView>(`/api/items/${encodeURIComponent(itemId.trim())}/images`, {
    method: 'POST',
    body: payload,
    timeoutMs: 25_000,
  });
}

export function deleteItemImage(
  itemId: string,
  imageId: string,
): Promise<DeleteItemImageResponse> {
  return request<DeleteItemImageResponse>(
    `/api/items/${encodeURIComponent(itemId.trim())}/images/${encodeURIComponent(imageId)}`,
    { method: 'DELETE' },
  );
}

export function itemImageUrl(itemId: string, imageId: string): string {
  return buildUrl(
    `/api/items/${encodeURIComponent(itemId.trim())}/images/${encodeURIComponent(imageId)}`,
  );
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

/** 看板抓取（P3，@experimental）：独立进程抓取，数值为抓取值，非官方 API 数据 */
export function getDashboard(): Promise<DashboardResponse> {
  return request<DashboardResponse>('/api/monitor/dashboard', { timeoutMs: 60_000 });
}

export function syncSellerItems(): Promise<SyncResult> {
  return request<SyncResult>('/api/items/sync-all', { method: 'POST', timeoutMs: 125_000 });
}
