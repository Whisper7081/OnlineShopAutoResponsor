import type {
  DeleteProfileResponse,
  PlaybookResponse,
  ProfilesResponse,
  ProfileView,
  SummariesResponse,
  SummaryView,
} from '../../shared/api';
import { request } from './client';

export function listProfiles(signal?: AbortSignal): Promise<ProfilesResponse> {
  return request<ProfilesResponse>('/api/learning/profiles', { signal });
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
