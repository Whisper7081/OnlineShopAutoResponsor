import type { RecoveryJob, RecoveryResponse } from '../../shared/api';
import { request } from './client';

export function listRecovery(signal?: AbortSignal): Promise<RecoveryResponse> {
  return request('/api/recovery', { signal });
}

export function resolveRecovery(id: string, resolution: 'confirmed' | 'cancelled'): Promise<RecoveryJob> {
  return request('/api/recovery/' + encodeURIComponent(id) + '/resolve', {
    method: 'POST', body: { resolution },
  });
}

export function retryNotification(id: string): Promise<RecoveryJob> {
  return request('/api/recovery/' + encodeURIComponent(id) + '/retry-notification', {
    method: 'POST', timeoutMs: 35_000,
  });
}
