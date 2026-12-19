import type {
  BuyerRecordView,
  DeleteProfileResponse,
  PlaybookResponse,
  ProfilesResponse,
  ProfileView,
  SummariesResponse,
  SummaryView,
} from '../../shared/api';
import { request } from './client';

export function listProfiles(q?: string, signal?: AbortSignal): Promise<ProfilesResponse> {
  const keyword = q?.trim();
  return request<ProfilesResponse>('/api/learning/profiles', {
    query: keyword ? { q: keyword } : undefined,
    signal,
  });
}

export function getBuyerRecord(buyerId: string, signal?: AbortSignal): Promise<BuyerRecordView> {
  return request<BuyerRecordView>(
    `/api/learning/profiles/${encodeURIComponent(buyerId)}/record`,
    { signal },
  );
}

export function markProfileReceived(buyerId: string): Promise<ProfileView> {
  return request<ProfileView>(
    `/api/learning/profiles/${encodeURIComponent(buyerId)}/received`,
    { method: 'POST' },
  );
}

export function deleteProfile(buyerId: string): Promise<DeleteProfileResponse> {
  return request<DeleteProfileResponse>(
    `/api/learning/profiles/${encodeURIComponent(buyerId)}`,
    { method: 'DELETE' },
  );
}

export function listSummaries(limit = 20, signal?: AbortSignal): Promise<SummariesResponse> {
  return request<SummariesResponse>('/api/learning/summaries', {
    query: { limit },
    signal,
  });
}

export function triggerSummarize(day?: string): Promise<SummaryView> {
  return request<SummaryView>('/api/learning/summarize', {
    method: 'POST',
    query: { day: day?.trim() || undefined },
    timeoutMs: 30_000,
  });
}

export function listPlaybook(signal?: AbortSignal): Promise<PlaybookResponse> {
  return request<PlaybookResponse>('/api/learning/playbook', { signal });
}
