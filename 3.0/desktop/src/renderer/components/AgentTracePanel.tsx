import { useCallback, useEffect, useState } from 'react';
import type { AgentTraceView } from '../../shared/api';
import { getSessionTraces } from '../api/adapters';
import { ApiError, toUserMessage } from '../api/errors';
import { formatTime } from '../utils/format';
import Badge from './ui/Badge';
import Button from './ui/Button';

interface AgentTracePanelProps {
  /** 会话寻址 UMO（默认由调用方拼为 xianyu_default:buyer:<buyerId>） */
  umo: string;
}

const STEP_LABEL: Record<string, string> = {
  tool_call: '工具调用',
  tool_rejected: '白名单拦截',
  final_reply: '生成回复',
  error: '异常',
  max_steps: '超步数兜底',
};

/**
 * 会话详情内的 Agent 运行轨迹面板。
 * 只读展示命中规则、工具调用链、护栏拦截与转人工原因。
 */
export default function AgentTracePanel({ umo }: AgentTracePanelProps) {
  const [traces, setTraces] = useState<AgentTraceView[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(
    async (signal?: AbortSignal): Promise<void> => {
      setLoading(true);
      setError(null);
      try {
        const res = await getSessionTraces(umo, 20, signal);
        setTraces(res.traces);
      } catch (err) {
        if (err instanceof ApiError && err.kind === 'aborted') return;
        setError(toUserMessage(err));
      } finally {
        if (!signal?.aborted) setLoading(false);
      }
    },
    [umo],
  );

  useEffect(() => {
    const controller = new AbortController();
    setTraces([]);
    setError(null);
    void load(controller.signal);
    return () => controller.abort();
  }, [load]);

  return (
    <div className="border-t border-slate-100 bg-slate-50/70 px-4 py-3">
      <div className="mb-2 flex items-center justify-between gap-2">
        <div className="min-w-0">
          <div className="text-xs font-semibold text-slate-700">Agent 运行轨迹</div>
          <div className="truncate font-mono text-[11px] text-slate-400">{umo}</div>
        </div>
        <Button size="sm" variant="ghost" loading={loading} onClick={() => void load()}>
          刷新轨迹
        </Button>
      </div>

      {error && <div className="text-xs text-rose-600">{error}</div>}

      {!error && !loading && traces.length === 0 && (
        <div className="rounded-lg border border-dashed border-slate-200 bg-white px-3 py-2 text-xs text-slate-400">
          暂无运行轨迹（消息走统一管线后会在此展示规则命中、工具调用与护栏结果）
        </div>
      )}

      {traces.length > 0 && (
        <div className="max-h-56 space-y-2 overflow-y-auto pr-1">
          {[...traces].reverse().map((trace, idx) => (
            <div
              key={`${trace.event_id}-${trace.ts}-${idx}`}
              className="rounded-lg border border-slate-200 bg-white p-2.5 text-xs"
            >
              <div className="flex flex-wrap items-center justify-between gap-1.5">
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="font-mono text-[11px] text-slate-500">
                    {formatTime(trace.ts)}
                  </span>
                  {trace.guard_blocked && <Badge tone="danger">护栏拦截</Badge>}
                  {trace.escalated && !trace.guard_blocked && (
                    <Badge tone="warning">已转人工</Badge>
                  )}
                  {!trace.escalated && !trace.guard_blocked && (
                    <Badge tone="success">自动回复</Badge>
                  )}
                </div>
                <span className="font-mono text-[11px] text-slate-400">{trace.total_ms} ms</span>
              </div>

              {trace.matched_rules.length > 0 && (
                <div className="mt-1.5 flex flex-wrap gap-1">
                  <span className="text-[11px] text-slate-500">命中规则：</span>
                  {trace.matched_rules.map((rule) => (
                    <Badge key={rule} tone="brand">
                      {rule}
                    </Badge>
                  ))}
                </div>
              )}

              {trace.steps.length > 0 && (
                <ol className="mt-1.5 space-y-1 border-l-2 border-slate-200 pl-2.5">
                  {trace.steps.map((step) => (
                    <li key={`${step.step}-${step.kind}-${step.tool_name}`} className="text-[11px]">
                      <span className="font-mono text-slate-400">#{step.step} </span>
                      <span className="font-medium text-slate-700">
                        {STEP_LABEL[step.kind] ?? step.kind}
                      </span>
                      {step.tool_name && (
                        <span className="ml-1 font-mono text-slate-600">{step.tool_name}</span>
                      )}
                      {step.access && (
                        <Badge
                          tone={step.access === 'write' ? 'warning' : 'success'}
                          className="ml-1"
                        >
                          {step.access === 'write' ? '写入' : '只读'}
                        </Badge>
                      )}
                      {step.summary && (
                        <span className="ml-1.5 text-slate-500">{step.summary}</span>
                      )}
                    </li>
                  ))}
                </ol>
              )}

              {(trace.guard_reasons.length > 0 || trace.escalation_reason) && (
                <div className="mt-1.5 rounded bg-rose-50 px-2 py-1 text-[11px] text-rose-700">
                  {trace.guard_reasons.length > 0
                    ? `拦截原因：${trace.guard_reasons.join('；')}`
                    : `转人工原因：${trace.escalation_reason}`}
                </div>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
