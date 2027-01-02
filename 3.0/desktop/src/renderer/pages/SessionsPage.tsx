import { useCallback, useState } from 'react';
import { SESSIONS_MAX_LIMIT } from '../../shared/api';
import { syncErrorMessage, toUserMessage, ApiError } from '../api/errors';
import { listSessions, syncConversations } from '../api/sessions';
import SessionDetail from '../components/SessionDetail';
import StateBadge from '../components/StateBadge';
import Button from '../components/ui/Button';
import Card from '../components/ui/Card';
import EmptyState from '../components/ui/EmptyState';
import Icon from '../components/ui/Icon';
import PageHeader from '../components/ui/PageHeader';
import Segmented from '../components/ui/Segmented';
import { TableSkeleton } from '../components/ui/Skeleton';
import { useDebouncedValue } from '../hooks/useDebouncedValue';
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

function initials(name: string): string {
  const trimmed = name.trim();
  if (!trimmed) return '?';
  return trimmed.slice(0, 1).toUpperCase();
}

export default function SessionsPage() {
  const [syncing, setSyncing] = useState(false);
  const [search, setSearch] = useState('');
  const filter = useSessionsStore((state) => state.filter);
  const items = useSessionsStore((state) => state.items);
  const total = useSessionsStore((state) => state.total);
  const loaded = useSessionsStore((state) => state.loaded);
  const selectedId = useSessionsStore((state) => state.selectedId);
  const setFilter = useSessionsStore((state) => state.setFilter);
  const select = useSessionsStore((state) => state.select);
  const applySnapshot = useSessionsStore((state) => state.applySnapshot);

  // 搜索输入防抖：连续按键只在停顿后发一次请求，避免旧响应与请求风暴。
  const trimmedQuery = useDebouncedValue(search.trim(), 300);

  const refresh = useCallback(
    async (signal?: AbortSignal): Promise<void> => {
      try {
        const params: { state?: 'auto' | 'paused' | 'closed'; q?: string; limit?: number } = {
          state: filter === 'all' ? undefined : filter,
          limit: Math.min(PAGE_LIMIT, SESSIONS_MAX_LIMIT),
        };
        if (trimmedQuery) params.q = trimmedQuery;
        const snapshot = await listSessions(params, signal);
        if (!signal?.aborted) applySnapshot(snapshot);
      } catch (error) {
        if (error instanceof ApiError && error.kind === 'aborted') return;
        toast.error(toUserMessage(error));
      }
    },
    [filter, trimmedQuery, applySnapshot],
  );

  const importHistory = async () => {
    setSyncing(true);
    try {
      const result = await syncConversations();
      if (result.failed) {
        toast.info(`新增 ${result.count} 条历史消息，${result.failed} 个会话未同步，可重试`);
      } else {
        toast.success(`新增 ${result.count} 条历史消息，未触发回复`);
      }
      await refresh();
    } catch (error) {
      toast.error(syncErrorMessage(error));
    } finally {
      setSyncing(false);
    }
  };

  usePolling(refresh, SESSIONS_POLL_MS, `${filter}:${trimmedQuery}`);

  return (
    <div className="page-shell">
      <PageHeader
        eyebrow="日常运营"
        title="会话监控"
        description="每 5 秒自动刷新会话状态；选中买家后可查看消息、暂停或恢复自动回复。"
        actions={
          <>
            <label className="relative block">
              <Icon
                name="search"
                size={15}
                className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-slate-400"
              />
              <input
                type="search"
                aria-label="搜索会话"
                placeholder="搜索买家昵称、ID、商品或消息…"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                className="input w-64 pl-8"
              />
            </label>
            <Segmented
              value={filter}
              options={FILTERS}
              onChange={setFilter}
              ariaLabel="会话状态筛选"
            />
            <Button
              variant="secondary"
              size="sm"
              loading={syncing}
              onClick={() => void importHistory()}
            >
              只读同步闲鱼会话
            </Button>
            <Button
              variant="secondary"
              size="sm"
              icon={<Icon name="refresh" size={14} />}
              onClick={() => void refresh()}
            >
              刷新
            </Button>
          </>
        }
      />

      <div className="flex min-h-0 flex-1 gap-4">
        <section className="flex min-w-0 flex-1 flex-col">
          <div className="mb-2 flex items-center justify-between gap-2 text-xs text-slate-500">
            <span>
              {loaded
                ? `共 ${total} 个会话${total > items.length ? `，显示最近 ${items.length} 个` : ''}（每 ${SESSIONS_POLL_MS / 1000} 秒刷新）`
                : '加载中…'}
            </span>
            <span className="hidden items-center gap-1 sm:flex">
              <Icon name="clock" size={12} />
              最近一次刷新：实时
            </span>
          </div>

          <Card className="min-h-0 flex-1 overflow-hidden" padded={false}>
            {!loaded ? (
              <TableSkeleton rows={6} columns={4} />
            ) : items.length === 0 ? (
              <EmptyState
                icon="chat"
                title="暂无会话"
                description={
                  trimmedQuery
                    ? '没有匹配当前关键词的会话，试试更短的关键词或清空搜索。'
                    : '收到买家消息后，会话会出现在这里；也可以在「登录态管理」确认闲鱼通道已连接。'
                }
                action={
                  trimmedQuery ? (
                    <Button variant="secondary" size="sm" onClick={() => setSearch('')}>
                      清空搜索
                    </Button>
                  ) : undefined
                }
              />
            ) : (
              <div className="h-full overflow-auto">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th className="px-4 py-2.5">买家</th>
                      <th className="px-3 py-2.5">状态</th>
                      <th className="px-3 py-2.5">最近消息</th>
                      <th className="hidden px-3 py-2.5 2xl:table-cell">消息数</th>
                      <th className="px-4 py-2.5">更新时间</th>
                    </tr>
                  </thead>
                  <tbody>
                    {items.map((item) => {
                      const displayName = item.buyer_nick || item.buyer_id;
                      return (
                        <tr
                          key={item.buyer_id}
                          data-selected={selectedId === item.buyer_id}
                          className="cursor-pointer"
                          onClick={() => select(item.buyer_id)}
                        >
                          <td className="px-4 py-2.5">
                            <div className="flex items-center gap-2.5">
                              <span
                                className={cn(
                                  'flex h-8 w-8 shrink-0 items-center justify-center rounded-full text-xs font-semibold',
                                  selectedId === item.buyer_id
                                    ? 'bg-brand-100 text-brand-700'
                                    : 'bg-slate-100 text-slate-600',
                                )}
                                aria-hidden="true"
                              >
                                {initials(displayName)}
                              </span>
                              <div className="min-w-0">
                                <div className="truncate text-sm font-medium text-slate-900">
                                  {displayName}
                                </div>
                                {item.buyer_nick && (
                                  <div className="truncate font-mono text-[11px] text-slate-400">
                                    {item.buyer_id}
                                  </div>
                                )}
                              </div>
                            </div>
                          </td>
                          <td className="px-3 py-2.5">
                            <StateBadge state={item.state} />
                          </td>
                          <td className="max-w-[18rem] px-3 py-2.5">
                            <div className="truncate text-sm text-slate-600">
                              {item.last_message ?? '—'}
                            </div>
                            {(Boolean(item.item_ids?.length) || Boolean(item.image_count)) && (
                              <div className="mt-0.5 flex gap-2 text-[10px] text-slate-400">
                                {item.item_ids && item.item_ids.length > 0 && (
                                  <span>商品 {item.item_ids.length}</span>
                                )}
                                {item.image_count !== undefined && item.image_count > 0 && (
                                  <span>图片 {item.image_count}</span>
                                )}
                              </div>
                            )}
                          </td>
                          <td className="hidden px-3 py-2.5 tabular-nums text-slate-600 2xl:table-cell">
                            {item.message_count}
                          </td>
                          <td className="whitespace-nowrap px-4 py-2.5 text-xs text-slate-500">
                            {formatTime(item.updated_at)}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </Card>
        </section>

        <aside className="w-[340px] shrink-0 2xl:w-[380px]">
          {selectedId ? (
            <SessionDetail key={selectedId} buyerId={selectedId} onChanged={() => void refresh()} />
          ) : (
            <Card className="h-full">
              <EmptyState
                icon="chat"
                title="选择左侧会话"
                description="查看买家消息、商品线索，并进行人工暂停或恢复自动回复。"
              />
            </Card>
          )}
        </aside>
      </div>
    </div>
  );
}
