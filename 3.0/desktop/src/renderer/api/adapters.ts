import type {
  AdapterHealthView,
  AdapterSchemasResponse,
  AdaptersListResponse,
  AdapterToggleRequest,
  JobToggleRequest,
  McpToolsResponse,
  PersonasResponse,
  PluginsResponse,
  PluginToggleRequest,
  PluginView,
  ScheduledJobView,
  SimulateInboundRequest,
  SimulateResponse,
  SchedulerJobsResponse,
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

export function getAgentTraces(
  limit = 50,
  umo = '',
  signal?: AbortSignal,
): Promise<TracesResponse> {
  return request<TracesResponse>('/api/agent/traces', {
    query: { limit, umo: umo.trim() || undefined },
    signal,
  });
}

export function simulateInbound(payload: SimulateInboundRequest): Promise<SimulateResponse> {
  return request<SimulateResponse>('/api/simulate/inbound', {
    method: 'POST',
    body: payload,
    timeoutMs: 40_000,
  });
}

export function listMcpTools(signal?: AbortSignal): Promise<McpToolsResponse> {
  return request<McpToolsResponse>('/api/mcp/tools', { signal });
}

export function listPersonas(signal?: AbortSignal): Promise<PersonasResponse> {
  return request<PersonasResponse>('/api/personas', { signal });
}

export function listPlugins(signal?: AbortSignal): Promise<PluginsResponse> {
  return request<PluginsResponse>('/api/plugins', { signal });
}

export function togglePlugin(
  pluginId: string,
  payload: PluginToggleRequest,
): Promise<PluginView> {
  return request<PluginView>(`/api/plugins/${encodeURIComponent(pluginId)}/toggle`, {
    method: 'POST',
    body: payload,
  });
}

export function listSchedulerJobs(signal?: AbortSignal): Promise<SchedulerJobsResponse> {
  return request<SchedulerJobsResponse>('/api/scheduler/jobs', { signal });
}

export function toggleSchedulerJob(
  jobId: string,
  payload: JobToggleRequest,
): Promise<ScheduledJobView> {
  return request<ScheduledJobView>(`/api/scheduler/jobs/${encodeURIComponent(jobId)}/toggle`, {
    method: 'POST',
    body: payload,
  });
}
