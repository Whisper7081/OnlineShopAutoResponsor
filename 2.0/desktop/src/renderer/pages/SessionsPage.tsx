import { useCallback, useState } from 'react';
import { SESSIONS_MAX_LIMIT } from '../../shared/api';
import { toUserMessage, ApiError } from '../api/errors';
import { listSessions } from '../api/sessions';
import SessionDetail from '../components/SessionDetail';
import StateBadge from '../components/StateBadge';
import { usePolling } from '../hooks/usePolling';
import { useSessionsStore, type SessionFilter } from '../stores/sessionsStore';
import { toast } from '../stores/toastStore';
import { cn, formatTime } from '../utils/format';

export const SESSIONS_POLL_MS = 5000;
const PAGE_LIMIT = 100;

const FILTERS: Array<{ value: SessionFilter; label: string }> = [
  { value: 'all', label: '全部' },
  { value: 'auto', label: '自动回复' },
  { value: 'paused', label: '已暂停' },
  { value: 'closed', label: '已关闭' },
];

export default function SessionsPage() {
  const [search, setSearch] = useState('');
  const filter = useSessionsStore((state) => state.filter);
  const items = useSessionsStore((state) => state.items);
  const total = useSessionsStore((state) => state.total);
  const loaded = useSessionsStore((state) => state.loaded);
  const selectedId = useSessionsStore((state) => state.selectedId);
  const setFilter = useSessionsStore((state) => state.setFilter);
  const select = useSessionsStore((state) => state.select);
  const applySnapshot = useSessionsStore((state) => state.applySnapshot);

  const trimmedQuery = search.trim();

  const refresh = useCallback(
    async (signal?: AbortSignal): Promise<void> => {
      try {
        const params: { state?: 'auto' | 'paused' | 'closed'; q?: string; limit?: number } = {
          state: filter === 'all' ? undefined : filter,
          limit: Math.min(PAGE_LIMIT, SESSIONS_MAX_LIMIT),
        };
        if (trimmedQuery) params.q = trimmedQuery;
        const snapshot = await listSessions(params, signal);
        applySnapshot(snapshot);
      } catch (error) {
        if (error instanceof ApiError && error.kind === 'aborted') return;
        toast.error(toUserMessage(error));
      }
    },
    [filter, trimmedQuery, applySnapshot],
  );

  usePolling(refresh, SESSIONS_POLL_MS, `${filter}:${trimmedQuery}`);

  return (
    <div className="flex h-full gap-4">
      <section className="flex min-w-0 flex-1 flex-col">
        <header className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <h1 className="text-lg font-semibold">会话监控</h1>
          <div className="flex flex-wrap items-center gap-2">
            <input
              type="search"
              aria-label="搜索会话"
              placeholder="搜索买家昵称、ID、商品或消息…"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              className="w-56 rounded-md border border-slate-300 bg-white px-2.5 py-1 text-sm text-slate-900 placeholder:text-slate-400"
            />
            <div className="flex gap-1" role="tablist" aria-label="会话状态筛选">
            {FILTERS.map((item) => (
              <button
                key={item.value}
                type="button"
                role="tab"
                aria-selected={filter === item.value}
                className={cn(
                  'rounded-md px-3 py-1 text-sm',
                  filter === item.value
                    ? 'bg-slate-900 text-white'
                    : 'bg-white text-slate-700 hover:bg-slate-100',
                )}
                onClick={() => setFilter(item.value)}
              >
                {item.label}
              </button>
            ))}
            </div>
          </div>
        </header>
        <p className="mb-2 text-xs text-slate-500">
          {loaded
            ? `共 ${total} 个会话${total > items.length ? `，显示最近 ${items.length} 个` : ''}（每 ${SESSIONS_POLL_MS / 1000} 秒刷新）`
            : '加载中…'}
        </p>
        <div className="min-h-0 flex-1 overflow-auto rounded-lg border border-slate-200 bg-white">
          <table className="w-full text-left text-sm">
            <thead className="sticky top-0 bg-slate-50 text-xs text-slate-500">
              <tr>
                <th className="px-3 py-2">买家</th>
                <th className="px-3 py-2">状态</th>
                <th className="px-3 py-2">最近消息</th>
                <th className="px-3 py-2">消息数</th>
                <th className="px-3 py-2">更新时间</th>
              </tr>
            </thead>
            <tbody>
              {items.map((item) => (
                <tr
                  key={item.buyer_id}
                  className={cn(
                    'cursor-pointer border-t border-slate-100 hover:bg-slate-50',
                    selectedId === item.buyer_id && 'bg-sky-50',
                  )}
                  onClick={() => select(item.buyer_id)}
                >
                  <td className="px-3 py-2">
                    <div className="text-sm font-medium text-slate-900">
                      {item.buyer_nick || item.buyer_id}
                    </div>
                    {item.buyer_nick && (
                      <div className="font-mono text-[11px] text-slate-400">{item.buyer_id}</div>
                    )}
                    {(Boolean(item.item_ids?.length) || Boolean(item.image_count)) && (
                      <div className="mt-0.5 flex gap-1.5 text-[10px] text-slate-500">
                        {item.item_ids && item.item_ids.length > 0 && (
                          <span>商品 {item.item_ids.length}</span>
                        )}
                        {item.image_count !== undefined && item.image_count > 0 && (
                          <span>图 {item.image_count}</span>
                        )}
                      </div>
                    )}
                  </td>
                  <td className="px-3 py-2">
                    <StateBadge state={item.state} />
                  </td>
                  <td className="max-w-xs truncate px-3 py-2 text-slate-600">
                    {item.last_message ?? '—'}
                  </td>
                  <td className="px-3 py-2">{item.message_count}</td>
                  <td className="whitespace-nowrap px-3 py-2 text-xs text-slate-500">
                    {formatTime(item.updated_at)}
                  </td>
                </tr>
              ))}
              {loaded && items.length === 0 && (
                <tr>
                  <td colSpan={5} className="px-3 py-8 text-center text-slate-400">
                    暂无会话
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </section>
      <aside className="w-96 shrink-0">
        {selectedId ? (
          <SessionDetail buyerId={selectedId} onChanged={() => void refresh()} />
        ) : (
          <div className="rounded-lg border border-dashed border-slate-300 p-6 text-center text-sm text-slate-400">
            选择左侧会话查看详情与人工接管
          </div>
        )}
      </aside>
    </div>
  );
}
