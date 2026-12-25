import type {
  AdapterHealthView,
  AdapterSchemasResponse,
  AdaptersListResponse,
  AdapterToggleRequest,
  TracesResponse,
} from '../../shared/api';
import { request } from './client';

export function getAdapterSchemas(signal?: AbortSignal): Promise<AdapterSchemasResponse> {
  return request<AdapterSchemasResponse>('/api/adapters/schemas', { signal });
}

export function listAdapters(signal?: AbortSignal): Promise<AdaptersListResponse> {
  return request<AdaptersListResponse>('/api/adapters', { signal });
}

export function toggleAdapter(
  instanceId: string,
  payload: AdapterToggleRequest,
): Promise<AdapterHealthView> {
  return request<AdapterHealthView>(`/api/adapters/${encodeURIComponent(instanceId)}/toggle`, {
    method: 'POST',
    body: payload,
  });
}

export function getSessionTraces(
  umo: string,
  limit = 20,
  signal?: AbortSignal,
): Promise<TracesResponse> {
  return request<TracesResponse>(`/api/sessions/${encodeURIComponent(umo)}/traces`, {
    query: { limit },
    signal,
  });
}
