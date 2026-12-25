import { useCallback, useEffect, useState, type FormEvent } from 'react';
import type { AgentTraceView } from '../../shared/api';
import { getAgentTraces, getSessionTraces } from '../api/adapters';
import { ApiError, toUserMessage } from '../api/errors';
import { cn } from '../utils/format';
import Badge from './ui/Badge';
import Button from './ui/Button';

interface AgentTracePanelProps {
  /** 会话寻址 UMO；提供时默认读取会话轨迹 */
  umo?: string;
  /** global：工作台的全局最近 Trace 查询（可按 UMO 筛选） */
  mode?: 'session' | 'global';
  limit?: number;
  /** 外部动作（如沙盒收到回复）递增后自动刷新 */
  refreshToken?: number;
}

const STEP_LABEL: Record<string, string> = {
  tool_call: '工具调用',
  tool_rejected: '白名单拦截',
  final_reply: '生成回复',
  error: '异常',
  max_steps: '超步数兜底',
};

function TraceCard({ trace }: { trace: AgentTraceView }) {
  return (
    <article className="rounded-xl border border-slate-200 bg-white p-3 text-xs shadow-[0_1px_2px_rgb(15_23_42/0.03)]">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-1.5">
          <time dateTime={trace.ts} className="font-mono text-[11px] text-slate-500">
            {trace.ts}
          </time>
          {trace.guard_blocked && <Badge tone="danger">护栏拦截</Badge>}
          {trace.escalated && <Badge tone="warning">已转人工</Badge>}
          {!trace.escalated && !trace.guard_blocked && (
            <Badge tone="success">自动回复</Badge>
          )}
        </div>
        <span className="font-mono text-[11px] text-slate-400">{trace.total_ms} ms</span>
      </div>

      <div className="mt-1 truncate font-mono text-[11px] text-slate-400" title={trace.umo}>
        UMO：{trace.umo}
      </div>

      {trace.matched_rules.length > 0 && (
        <div className="mt-2 flex flex-wrap items-center gap-1">
          <span className="text-[11px] text-slate-500">命中规则：</span>
          {trace.matched_rules.map((rule) => (
            <Badge key={rule} tone="brand">
              {rule}
            </Badge>
          ))}
        </div>
      )}

      {trace.steps.length > 0 && (
        <details className="group mt-2 rounded-lg border border-slate-100 bg-slate-50/70">
          <summary className="flex cursor-pointer list-none items-center gap-1.5 px-2.5 py-2 text-[11px] font-medium text-slate-600">
            <span className="transition-transform group-open:rotate-90" aria-hidden="true">
              ›
            </span>
            展开调用链（{trace.steps.length} 步）
          </summary>
          <ol className="space-y-2 border-t border-slate-100 px-3 py-2.5">
            {trace.steps.map((step) => (
              <li
                key={`${step.step}-${step.kind}-${step.tool_name}-${step.duration_ms}`}
                className="relative border-l-2 border-slate-200 pl-2.5"
              >
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="font-mono text-slate-400">#{step.step}</span>
                  <span className="font-medium text-slate-700">
                    {STEP_LABEL[step.kind] ?? step.kind}
                  </span>
                  <code className="rounded bg-slate-100 px-1 text-[10px] text-slate-500">
                    {step.kind}
                  </code>
                  {step.tool_name && (
                    <span className="font-mono text-slate-700">{step.tool_name}</span>
                  )}
                  {step.access && (
                    <Badge tone={step.access === 'write' ? 'warning' : 'success'}>
                      {step.access === 'write' ? '写入' : '只读'}
                    </Badge>
                  )}
                  <Badge tone={step.ok ? 'success' : 'danger'}>
                    {step.ok ? '成功' : '失败'}
                  </Badge>
                  <span className="text-[11px] text-slate-400">{step.duration_ms} ms</span>
                </div>
                {step.summary && (
                  <div className="mt-1 whitespace-pre-wrap break-words text-[11px] text-slate-500">
                    {step.summary}
                  </div>
                )}
              </li>
            ))}
          </ol>
        </details>
      )}

      {(trace.guard_reasons.length > 0 || trace.guard_blocked) && (
        <div className="mt-2 rounded bg-rose-50 px-2 py-1 text-[11px] text-rose-700">
          拦截原因：{trace.guard_reasons.length > 0 ? trace.guard_reasons.join('；') : '已拦截'}
        </div>
      )}
      {trace.escalated && (
        <div className="mt-1.5 rounded bg-amber-50 px-2 py-1 text-[11px] text-amber-800">
          转人工原因：{trace.escalation_reason || '未提供'}
        </div>
      )}
    </article>
  );
}

/**
 * Agent 调用链查看器。
 * - 会话模式：读取 `/api/sessions/{umo}/traces`；
 * - 全局模式：读取 `/api/agent/traces`，可按 UMO 筛选或留空查看最近全部轨迹。
 */
export default function AgentTracePanel({
  umo = '',
  mode,
  limit = 50,
  refreshToken = 0,
}: AgentTracePanelProps) {
  const globalMode = mode === 'global' || !umo;
  const [traces, setTraces] = useState<AgentTraceView[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [filterInput, setFilterInput] = useState('');
  const [appliedFilter, setAppliedFilter] = useState('');
  const [localRefresh, setLocalRefresh] = useState(0);

  const load = useCallback(
    async (signal?: AbortSignal): Promise<void> => {
      setLoading(true);
      setError(null);
      try {
        const res = globalMode
          ? await getAgentTraces(limit, appliedFilter, signal)
          : await getSessionTraces(umo, limit, signal);
        if (!signal?.aborted) setTraces(res.traces);
      } catch (err) {
        if (err instanceof ApiError && err.kind === 'aborted') return;
        if (!signal?.aborted) setError(toUserMessage(err));
      } finally {
        if (!signal?.aborted) setLoading(false);
      }
    },
    [appliedFilter, globalMode, limit, umo],
  );

  useEffect(() => {
    const controller = new AbortController();
    setTraces([]);
    setError(null);
    void load(controller.signal);
    return () => controller.abort();
  }, [load, refreshToken, localRefresh]);

  const handleFilter = (event: FormEvent<HTMLFormElement>): void => {
    event.preventDefault();
    const next = filterInput.trim();
    if (next === appliedFilter) {
      setLocalRefresh((value) => value + 1);
    } else {
      setAppliedFilter(next);
    }
  };

  const ordered = globalMode ? traces : [...traces].reverse();

  return (
    <div className={cn('space-y-2', !globalMode && 'border-t border-slate-100 bg-slate-50/70 px-4 py-3')}>
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="text-xs font-semibold text-slate-700">Agent 运行轨迹 Trace</div>
          <div className="mt-0.5 truncate font-mono text-[11px] text-slate-400">
            {globalMode
              ? appliedFilter
                ? `筛选 UMO：${appliedFilter}`
                : '全部最近轨迹'
              : umo}
          </div>
        </div>
        <Button
          size="sm"
          variant="ghost"
          loading={loading}
          onClick={() => setLocalRefresh((value) => value + 1)}
        >
          {globalMode ? '刷新' : '刷新轨迹'}
        </Button>
      </div>

      {globalMode && (
        <form className="flex flex-wrap gap-2" onSubmit={handleFilter}>
          <input
            type="search"
            aria-label="按 UMO 筛选 Trace"
            className="input input-sm min-w-[12rem] flex-1 font-mono"
            placeholder="例如 xianyu_default:buyer:debug_buyer_1（留空查看全部）"
            value={filterInput}
            onChange={(event) => setFilterInput(event.target.value)}
          />
          <Button type="submit" size="sm" variant="secondary">
            筛选
          </Button>
        </form>
      )}

      {error && (
        <div className="text-xs text-rose-600">{error}</div>
      )}

      {!error && !loading && ordered.length === 0 && (
        <div className="rounded-lg border border-dashed border-slate-200 bg-white px-3 py-3 text-xs text-slate-400">
          暂无运行轨迹（消息经过 Agent 后会在此展示规则命中、工具调用与护栏结果）
        </div>
      )}

      {ordered.length > 0 && (
        <div
          className={cn(
            'space-y-2 overflow-y-auto pr-1',
            globalMode ? 'max-h-[62vh]' : 'max-h-56',
          )}
        >
          {ordered.map((trace, idx) => (
            <TraceCard key={`${trace.event_id}-${trace.ts}-${idx}`} trace={trace} />
          ))}
        </div>
      )}
    </div>
  );
}
