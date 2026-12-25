import { useCallback, useEffect, useState } from 'react';
import type {
  McpServerStatusView,
  PersonaView,
  PluginView,
  ScheduledJobView,
} from '../../shared/api';
import {
  listMcpTools,
  listPersonas,
  listPlugins,
  listSchedulerJobs,
  togglePlugin,
  toggleSchedulerJob,
} from '../api/adapters';
import { ApiError, toUserMessage } from '../api/errors';
import { toast } from '../stores/toastStore';
import Badge, { StatusDot } from './ui/Badge';
import Button from './ui/Button';

/**
 * AstrBot 扩展控制面面板：只读展示 MCP 工具池与 Persona 人设，
 * 支持轻量插件与 UMO 定时任务的热启停控制。
 */
export default function AgentExtensionsPanel() {
  const [mcpServers, setMcpServers] = useState<McpServerStatusView[]>([]);
  const [personas, setPersonas] = useState<PersonaView[]>([]);
  const [plugins, setPlugins] = useState<PluginView[]>([]);
  const [jobs, setJobs] = useState<ScheduledJobView[]>([]);
  const [loading, setLoading] = useState(true);
  const [busyPlugin, setBusyPlugin] = useState<string | null>(null);
  const [busyJob, setBusyJob] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async (signal?: AbortSignal): Promise<void> => {
    setLoading(true);
    setError(null);
    try {
      const [mcpRes, personaRes, pluginRes, jobRes] = await Promise.all([
        listMcpTools(signal),
        listPersonas(signal),
        listPlugins(signal),
        listSchedulerJobs(signal),
      ]);
      setMcpServers(mcpRes.servers);
      setPersonas(personaRes.personas);
      setPlugins(pluginRes.plugins);
      setJobs(jobRes.jobs);
    } catch (err) {
      if (err instanceof ApiError && err.kind === 'aborted') return;
      setError(toUserMessage(err));
    } finally {
      if (!signal?.aborted) setLoading(false);
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void load(controller.signal);
    return () => controller.abort();
  }, [load]);

  const handleTogglePlugin = async (plugin: PluginView): Promise<void> => {
    setBusyPlugin(plugin.plugin_id);
    try {
      const updated = await togglePlugin(plugin.plugin_id, { enabled: !plugin.enabled });
      setPlugins((prev) =>
        prev.map((item) => (item.plugin_id === updated.plugin_id ? updated : item)),
      );
      toast.success(updated.enabled ? `已启用插件 ${updated.name}` : `已停用插件 ${updated.name}`);
    } catch (err) {
      toast.error(toUserMessage(err));
    } finally {
      setBusyPlugin(null);
    }
  };

  const handleToggleJob = async (job: ScheduledJobView): Promise<void> => {
    setBusyJob(job.job_id);
    try {
      const updated = await toggleSchedulerJob(job.job_id, { enabled: !job.enabled });
      setJobs((prev) => prev.map((item) => (item.job_id === updated.job_id ? updated : item)));
      toast.success(updated.enabled ? `已启用任务 ${updated.name}` : `已停用任务 ${updated.name}`);
    } catch (err) {
      toast.error(toUserMessage(err));
    } finally {
      setBusyJob(null);
    }
  };

  return (
    <div className="space-y-5">
      <div className="flex items-center justify-between gap-2">
        <div>
          <h3 className="text-sm font-semibold text-slate-900">
            Agent 扩展控制面（MCP / 人设 / 插件 / 定时任务）
          </h3>
          <p className="mt-0.5 text-xs text-slate-500">
            数据实时来自后端控制面接口；MCP 鉴权密钥仅由环境变量托管，不在此展示。
          </p>
        </div>
        <Button size="sm" variant="secondary" loading={loading} onClick={() => void load()}>
          刷新扩展状态
        </Button>
      </div>

      {error && (
        <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
          {error}
        </div>
      )}

      {/* 1. MCP 外部工具池 */}
      <div className="space-y-2">
        <div className="text-xs font-semibold text-slate-700">
          MCP 外部工具池（{mcpServers.length} 个服务）
        </div>
        {mcpServers.length === 0 ? (
          <div className="rounded-lg border border-dashed border-slate-200 bg-slate-50 px-3 py-3 text-xs text-slate-500">
            暂未配置 MCP Server
          </div>
        ) : (
          <div className="grid gap-3 md:grid-cols-2">
            {mcpServers.map((srv) => (
              <div
                key={srv.name}
                className="rounded-lg border border-slate-200 bg-white p-3 text-xs"
              >
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <StatusDot
                      tone={srv.connected ? 'success' : 'danger'}
                      label={`${srv.name} ${srv.connected ? '已连接' : '未连接'}`}
                    />
                    <span className="font-mono font-semibold text-slate-900">{srv.name}</span>
                    <Badge tone="info">{srv.transport}</Badge>
                  </div>
                  <span className="text-slate-500">{srv.tool_count} 个工具</span>
                </div>
                {srv.last_error && (
                  <div className="mt-1.5 rounded bg-rose-50 px-2 py-1 text-[11px] text-rose-700">
                    {srv.last_error}
                  </div>
                )}
                {srv.tools.length > 0 && (
                  <div className="mt-2 space-y-1 border-t border-slate-100 pt-2">
                    {srv.tools.map((tool) => (
                      <div key={tool.name} className="flex items-center justify-between gap-2">
                        <span className="truncate font-mono text-[11px] text-slate-700">
                          {tool.name}
                        </span>
                        <Badge tone={tool.access === 'write' ? 'warning' : 'success'}>
                          {tool.access === 'write' ? '写入' : '只读'}
                        </Badge>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            ))}
          </div>
        )}
      </div>

      {/* 2. Persona 场景人设 */}
      <div className="space-y-2">
        <div className="text-xs font-semibold text-slate-700">
          Persona 场景人设（{personas.length} 个）
        </div>
        {personas.length === 0 ? (
          <div className="rounded-lg border border-dashed border-slate-200 bg-slate-50 px-3 py-3 text-xs text-slate-500">
            暂无人设数据
          </div>
        ) : (
          <div className="grid gap-2 md:grid-cols-2">
            {personas.map((persona) => (
              <div
                key={persona.persona_id}
                className="rounded-lg border border-slate-200 bg-white p-3 text-xs"
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="font-semibold text-slate-900">{persona.name}</span>
                  <span className="font-mono text-[11px] text-slate-400">
                    {persona.persona_id}
                  </span>
                </div>
                <div className="mt-1.5 flex flex-wrap gap-1">
                  {persona.umo_prefixes.length === 0 ? (
                    <Badge tone="neutral">默认兜底</Badge>
                  ) : (
                    persona.umo_prefixes.map((prefix) => (
                      <Badge key={prefix} tone="info">
                        {prefix}
                      </Badge>
                    ))
                  )}
                  {persona.has_appendix && <Badge tone="brand">含附加人设</Badge>}
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* 3. 轻量插件 */}
      <div className="space-y-2">
        <div className="text-xs font-semibold text-slate-700">
          轻量插件（{plugins.length} 个）
        </div>
        {plugins.length === 0 ? (
          <div className="rounded-lg border border-dashed border-slate-200 bg-slate-50 px-3 py-3 text-xs text-slate-500">
            暂无已注册插件
          </div>
        ) : (
          <div className="space-y-2">
            {plugins.map((plugin) => (
              <div
                key={plugin.plugin_id}
                className="flex items-center justify-between gap-3 rounded-lg border border-slate-200 bg-white px-3 py-2.5 text-xs"
              >
                <div className="min-w-0">
                  <div className="flex items-center gap-2">
                    <StatusDot
                      tone={plugin.enabled ? 'success' : 'neutral'}
                      label={`${plugin.name} ${plugin.enabled ? '已启用' : '已停用'}`}
                    />
                    <span className="font-semibold text-slate-900">{plugin.name}</span>
                    <Badge tone="neutral">v{plugin.version}</Badge>
                  </div>
                  {plugin.description && (
                    <div className="mt-0.5 text-[11px] text-slate-500">{plugin.description}</div>
                  )}
                </div>
                <Button
                  size="sm"
                  variant={plugin.enabled ? 'secondary' : 'primary'}
                  loading={busyPlugin === plugin.plugin_id}
                  onClick={() => void handleTogglePlugin(plugin)}
                >
                  {plugin.enabled ? '停用' : '启用'}
                </Button>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* 4. UMO 定时任务 */}
      <div className="space-y-2">
        <div className="text-xs font-semibold text-slate-700">
          UMO 定时任务（{jobs.length} 个）
        </div>
        {jobs.length === 0 ? (
          <div className="rounded-lg border border-dashed border-slate-200 bg-slate-50 px-3 py-3 text-xs text-slate-500">
            暂无已注册定时任务
          </div>
        ) : (
          <div className="space-y-2">
            {jobs.map((job) => (
              <div
                key={job.job_id}
                className="flex items-center justify-between gap-3 rounded-lg border border-slate-200 bg-white px-3 py-2.5 text-xs"
              >
                <div className="min-w-0">
                  <div className="flex flex-wrap items-center gap-2">
                    <StatusDot
                      tone={job.enabled ? 'success' : 'neutral'}
                      label={`${job.name} ${job.enabled ? '已启用' : '已停用'}`}
                    />
                    <span className="font-semibold text-slate-900">{job.name}</span>
                    <Badge tone="info">每 {job.interval_seconds}s</Badge>
                    <span className="text-[11px] text-slate-400">已运行 {job.run_count} 次</span>
                  </div>
                  <div className="mt-0.5 truncate font-mono text-[11px] text-slate-500">
                    {job.umo}
                  </div>
                  {job.last_error && (
                    <div className="mt-1 rounded bg-rose-50 px-2 py-0.5 text-[11px] text-rose-700">
                      {job.last_error}
                    </div>
                  )}
                </div>
                <Button
                  size="sm"
                  variant={job.enabled ? 'secondary' : 'primary'}
                  loading={busyJob === job.job_id}
                  onClick={() => void handleToggleJob(job)}
                >
                  {job.enabled ? '停用' : '启用'}
                </Button>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
