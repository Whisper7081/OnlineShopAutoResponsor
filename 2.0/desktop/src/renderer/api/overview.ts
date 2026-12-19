import type { MonitorOverviewResponse } from '../../shared/api';
import { request } from './client';

export function getMonitorOverview(
  days = 7,
  signal?: AbortSignal,
): Promise<MonitorOverviewResponse> {
  return request<MonitorOverviewResponse>(`/api/monitor/overview?days=${encodeURIComponent(String(days))}`, {
    signal,
  });
}
