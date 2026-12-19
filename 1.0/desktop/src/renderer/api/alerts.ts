import type { AlertKind, AlertsResponse } from '../../shared/api';
import { request } from './client';

export interface AlertsQuery {
  limit?: number;
  kind?: AlertKind;
  includeSystem?: boolean;
}

export function listAlerts(query: AlertsQuery, signal?: AbortSignal): Promise<AlertsResponse> {
  return request<AlertsResponse>('/api/alerts', {
    query: {
      limit: query.limit,
      kind: query.kind,
      include_system: query.includeSystem ? 'true' : undefined,
    },
    signal,
  });
}
