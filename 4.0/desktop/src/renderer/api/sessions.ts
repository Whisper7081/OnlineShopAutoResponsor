import type {
  SyncResult,
  PauseRequest,
  ResumeRequest,
  ResumeResponse,
  SessionState,
  SessionsResponse,
  SessionView,
} from '../../shared/api';
import { request } from './client';

export function listSessions(
  params: { state?: SessionState; q?: string; limit?: number },
  signal?: AbortSignal,
): Promise<SessionsResponse> {
  return request<SessionsResponse>('/api/sessions', {
    query: { state: params.state, q: params.q, limit: params.limit },
    signal,
  });
}

/** 注意：后端会为未知 buyer_id 创建会话，只对列表里已有的买家调用 */
export function getSession(buyerId: string, signal?: AbortSignal): Promise<SessionView> {
  return request<SessionView>(`/api/sessions/${encodeURIComponent(buyerId)}`, { signal });
}

export function pauseSession(buyerId: string, body: PauseRequest): Promise<SessionView> {
  return request<SessionView>(`/api/sessions/${encodeURIComponent(buyerId)}/pause`, {
    method: 'POST',
    body,
  });
}

export function resumeSession(buyerId: string, body: ResumeRequest): Promise<ResumeResponse> {
  return request<ResumeResponse>(`/api/sessions/${encodeURIComponent(buyerId)}/resume`, {
    method: 'POST',
    body,
  });
}

export function syncConversations(): Promise<SyncResult> {
  return request<SyncResult>('/api/xianyu/sync-conversations', { method: 'POST', timeoutMs: 125_000 });
}
