import { useCallback, useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { ALERTS_MAX_LIMIT, type AlertKind, type AlertsResponse } from '../../shared/api';
import { listAlerts } from '../api/alerts';
import { ApiError, toUserMessage } from '../api/errors';
import { useSessionsStore } from '../stores/sessionsStore';
import { toast } from '../stores/toastStore';
import { cn, formatTime } from '../utils/format';

type KindFilter = AlertKind | 'all';

const KIND_TABS: Array<{ value: KindFilter; label: string }> = [
  { value: 'all', label: '全部' },
  { value: 'escalation', label: '捞人' },
  { value: 'customization', label: '定制' },
  { value: 'alert', label: '告警' },
  { value: 'system', label: '系统' },
];

const KIND_LABEL: Record<string, string> = {
  escalation: '捞人',
  customization: '定制',
  alert: '告警',
  system: '系统',
};

const KIND_BADGE: Record<string, string> = {
  escalation: 'bg-amber-100 text-amber-800',
  customization: 'bg-indigo-100 text-indigo-800',
  alert: 'bg-rose-100 text-rose-800',
  system: 'bg-slate-200 text-slate-700',
};

const LIMIT_OPTIONS = [50, 100, 200, ALERTS_MAX_LIMIT];

/**
 * 页面 3：告警与捞人记录（AGENTS.md §11.5）
 * 从后端 `/api/alerts`（审计派生）读取捞人 / 定制 / 告警 / 系统事件，支持一键跳转对应会话。
 */
export default function AlertsPage() {
  const navigate = useNavigate();
  const selectSession = useSessionsStore((state) => state.select);

  const [kind, setKind] = useState<KindFilter>('all');
  const [includeSystem, setIncludeSystem] = useState(false);
  const [limit, setLimit] = useState(100);
  const [data, setData] = useState<AlertsResponse | null>(null);
  const [loading, setLoading] = useState(false);

  const load = useCallback(
    async (signal?: AbortSignal): Promise<void> => {
      setLoading(true);
      try {
        const effectiveIncludeSystem = kind === 'system' ? true : includeSystem;
        const result = await listAlerts(
          {
            kind: kind === 'all' ? undefined : kind,
            includeSystem: effectiveIncludeSystem,
            limit,
          },
          signal,
        );
        setData(result);
      } catch (error) {
        if (error instanceof ApiError && error.kind === 'aborted') return;
        toast.error(toUserMessage(error));
      } finally {
        if (!signal?.aborted) setLoading(false);
      }
    },
    [kind, includeSystem, limit],
  );

  useEffect(() => {
    const controller = new AbortController();
    void load(controller.signal);
    return () => controller.abort();
  }, [load]);

  const jumpToSession = (buyerId: string): void => {
    selectSession(buyerId);
    navigate('/sessions');
  };

  return (
    <div className="flex h-full flex-col">
      <header className="mb-3 flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-lg font-semibold">告警与捞人记录</h1>
          <p className="text-xs text-slate-500">
            汇总人工捞人、定制单转发与异常告警；点击买家可直达会话接管。
          </p>
        </div>
        <div className="flex items-center gap-2">
          <div className="flex gap-1" role="tablist" aria-label="告警类型筛选">
            {KIND_TABS.map((tab) => (
              <button
                key={tab.value}
                type="button"
                role="tab"
                aria-selected={kind === tab.value}
                className={cn(
                  'rounded-md px-3 py-1 text-sm',
                  kind === tab.value
                    ? 'bg-slate-900 text-white'
                    : 'bg-white text-slate-700 hover:bg-slate-100',
                )}
                onClick={() => setKind(tab.value)}
              >
                {tab.label}
              </button>
            ))}
          </div>
          <button
            type="button"
            className="rounded-md border border-slate-300 bg-white px-3 py-1 text-sm text-slate-700 hover:bg-slate-50 disabled:opacity-50"
            disabled={loading}
            onClick={() => void load()}
          >
            {loading ? '刷新中…' : '刷新'}
          </button>
        </div>
      </header>

      <div className="mb-2 flex flex-wrap items-center justify-between gap-3 text-xs text-slate-500">
        <span>
          {data
            ? `共 ${data.count} 条${data.count > data.alerts.length ? `，显示最近 ${data.alerts.length} 条` : ''}`
            : '加载中…'}
        </span>
        <div className="flex items-center gap-4">
          {kind === 'all' && (
            <label className="flex items-center gap-1.5">
              <input
                type="checkbox"
                checked={includeSystem}
                onChange={(e) => setIncludeSystem(e.target.checked)}
              />
              <span>包含系统事件</span>
            </label>
          )}
          <label className="flex items-center gap-1.5">
            <span>条数</span>
            <select
              className="rounded border border-slate-300 bg-white px-2 py-0.5 text-slate-700"
              value={limit}
              onChange={(e) => setLimit(Number(e.target.value))}
            >
              {LIMIT_OPTIONS.map((option) => (
                <option key={option} value={option}>
                  {option}
                </option>
              ))}
            </select>
          </label>
        </div>
      </div>

      <div className="min-h-0 flex-1 overflow-auto rounded-lg border border-slate-200 bg-white">
        <table className="w-full text-left text-sm">
          <thead className="sticky top-0 bg-slate-50 text-xs text-slate-500">
            <tr>
              <th className="px-3 py-2">时间</th>
              <th className="px-3 py-2">分类</th>
              <th className="px-3 py-2">事件</th>
              <th className="px-3 py-2">买家</th>
              <th className="px-3 py-2">摘要与详情</th>
              <th className="px-3 py-2">操作</th>
            </tr>
          </thead>
          <tbody>
            {data?.alerts.map((item, index) => {
              const details = Object.entries(item.detail);
              return (
                <tr key={`${item.ts}-${index}`} className="border-t border-slate-100 align-top">
                  <td className="whitespace-nowrap px-3 py-2 text-xs text-slate-500">
                    {formatTime(item.ts)}
                  </td>
                  <td className="px-3 py-2">
                    <span
                      className={cn(
                        'inline-block rounded px-2 py-0.5 text-xs font-medium',
                        KIND_BADGE[item.kind] ?? 'bg-slate-100 text-slate-700',
                      )}
                    >
                      {KIND_LABEL[item.kind] ?? item.kind}
                    </span>
                  </td>
                  <td className="px-3 py-2 font-mono text-xs">{item.event}</td>
                  <td className="px-3 py-2 font-mono text-xs">{item.buyer_id || '—'}</td>
                  <td className="max-w-md px-3 py-2 text-slate-700">
                    <div>{item.summary || '—'}</div>
                    {details.length > 0 && (
                      <div className="mt-1 flex flex-wrap gap-1.5">
                        {details.map(([k, v]) => (
                          <span
                            key={k}
                            className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-xs text-slate-600"
                          >
                            {k}: {v}
                          </span>
                        ))}
                      </div>
                    )}
                  </td>
                  <td className="whitespace-nowrap px-3 py-2">
                    {item.buyer_id ? (
                      <button
                        type="button"
                        className="rounded border border-slate-300 px-2 py-0.5 text-xs text-slate-700 hover:bg-slate-100"
                        onClick={() => jumpToSession(item.buyer_id)}
                      >
                        查看会话
                      </button>
                    ) : (
                      <span className="text-xs text-slate-400">—</span>
                    )}
                  </td>
                </tr>
              );
            })}
            {data && data.alerts.length === 0 && (
              <tr>
                <td colSpan={6} className="px-3 py-8 text-center text-slate-400">
                  暂无告警或捞人记录
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
