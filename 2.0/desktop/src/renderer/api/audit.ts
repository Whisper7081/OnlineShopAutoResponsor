import type { AuditResponse } from '../../shared/api';
import { request } from './client';

export interface AuditQuery {
  limit?: number;
  event?: string;
  buyerId?: string;
}

export function readAudit(query: AuditQuery, signal?: AbortSignal): Promise<AuditResponse> {
  return request<AuditResponse>('/api/audit', {
    query: { limit: query.limit, event: query.event?.trim(), buyer_id: query.buyerId?.trim() },
    signal,
  });
}
