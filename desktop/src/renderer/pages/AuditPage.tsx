import { useCallback, useEffect, useState, type FormEvent } from 'react';
import { AUDIT_MAX_LIMIT, type AuditResponse } from '../../shared/api';
import { readAudit, type AuditQuery } from '../api/audit';
import { ApiError, toUserMessage } from '../api/errors';
import { toast } from '../stores/toastStore';
import { cn, formatTime } from '../utils/format';

const LIMIT_OPTIONS = [50, 100, 200, AUDIT_MAX_LIMIT];

/** 审计日志（页面 4 的审计部分）：按事件名 / 买家精确过滤，时间倒序 */
export default function AuditPage() {
  const [event, setEvent] = useState('');
  const [buyerId, setBuyerId] = useState('');
  const [limit, setLimit] = useState(100);
  const [query, setQuery] = useState<AuditQuery>({ limit: 100 });
  const [data, setData] = useState<AuditResponse | null>(null);
  const [loading, setLoading] = useState(false);

  const load = useCallback(async (current: AuditQuery, signal?: AbortSignal): Promise<void> => {
    setLoading(true);
    try {
      setData(await readAudit(current, signal));
    } catch (error) {
      if (error instanceof ApiError && error.kind === 'aborted') return;
      toast.error(toUserMessage(error));
    } finally {
      if (!signal?.aborted) setLoading(false);
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void load(query, controller.signal);
    return () => controller.abort();
  }, [query, load]);

  const submit = (formEvent: FormEvent<HTMLFormElement>): void => {
    formEvent.preventDefault();
    setQuery({ limit, event: event.trim() || undefined, buyerId: buyerId.trim() || undefined });
  };

  return (
    <div className="flex h-full flex-col">
      <h1 className="mb-3 text-lg font-semibold">审计日志</h1>
      <form className="mb-3 flex flex-wrap items-end gap-3" onSubmit={submit}>
        <label className="flex flex-col text-xs text-slate-500">
          事件名（精确匹配）
          <input
            className="mt-1 w-56 rounded-md border border-slate-300 px-2 py-1 text-sm text-slate-900"
            placeholder="如 session.pause"
            value={event}
            maxLength={100}
            onChange={(e) => setEvent(e.target.value)}
          />
        </label>
        <label className="flex flex-col text-xs text-slate-500">
          买家 ID
          <input
            className="mt-1 w-48 rounded-md border border-slate-300 px-2 py-1 text-sm text-slate-900"
            value={buyerId}
            maxLength={100}
            onChange={(e) => setBuyerId(e.target.value)}
          />
        </label>
        <label className="flex flex-col text-xs text-slate-500">
          条数
          <select
            className="mt-1 rounded-md border border-slate-300 px-2 py-1 text-sm text-slate-900"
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
        <button
          type="submit"
          className="rounded-md bg-slate-900 px-3 py-1.5 text-sm text-white hover:bg-slate-700 disabled:opacity-50"
          disabled={loading}
        >
          {loading ? '查询中…' : '查询'}
        </button>
        <button
          type="button"
          className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-sm text-slate-700 hover:bg-slate-50 disabled:opacity-50"
          disabled={loading}
          onClick={() => {
            setEvent('');
            setBuyerId('');
            setLimit(100);
            setQuery({ limit: 100 });
          }}
        >
          重置
        </button>
      </form>
      <p className="mb-2 text-xs text-slate-500">
        {data
          ? `共 ${data.count} 条${data.count > data.entries.length ? `，显示最近 ${data.entries.length} 条` : ''}`
          : '加载中…'}
      </p>
      <div className="min-h-0 flex-1 overflow-auto rounded-lg border border-slate-200 bg-white">
        <table className="w-full text-left text-sm">
          <thead className="sticky top-0 bg-slate-50 text-xs text-slate-500">
            <tr>
              <th className="px-3 py-2">时间</th>
              <th className="px-3 py-2">事件</th>
              <th className="px-3 py-2">操作方</th>
              <th className="px-3 py-2">对象</th>
              <th className="px-3 py-2">摘要</th>
              <th className="px-3 py-2">结果</th>
            </tr>
          </thead>
          <tbody>
            {data?.entries.map((entry, index) => (
              <tr key={`${entry.ts}-${index}`} className="border-t border-slate-100 align-top">
                <td className="whitespace-nowrap px-3 py-2 text-xs text-slate-500">
                  {formatTime(entry.ts)}
                </td>
                <td className="px-3 py-2 font-mono text-xs">{entry.event}</td>
                <td className="px-3 py-2 text-xs">{entry.actor}</td>
                <td className="px-3 py-2 font-mono text-xs">{entry.target || '—'}</td>
                <td className="max-w-md px-3 py-2 text-slate-600">{entry.summary || '—'}</td>
                <td
                  className={cn(
                    'px-3 py-2 text-xs',
                    entry.result === 'ok' ? 'text-emerald-700' : 'text-rose-700',
                  )}
                >
                  {entry.result}
                </td>
              </tr>
            ))}
            {data && data.entries.length === 0 && (
              <tr>
                <td colSpan={6} className="px-3 py-8 text-center text-slate-400">
                  没有符合条件的审计记录
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
