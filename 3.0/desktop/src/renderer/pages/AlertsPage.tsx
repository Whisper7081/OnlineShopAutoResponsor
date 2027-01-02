import { useCallback, useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { ALERTS_MAX_LIMIT, type AlertKind, type AlertsResponse } from '../../shared/api';
import { listAlerts } from '../api/alerts';
import { ApiError, toUserMessage } from '../api/errors';
import Badge, { type BadgeTone } from '../components/ui/Badge';
import Button from '../components/ui/Button';
import Card from '../components/ui/Card';
import EmptyState from '../components/ui/EmptyState';
import Icon from '../components/ui/Icon';
import PageHeader from '../components/ui/PageHeader';
import RecoveryPanel from '../components/RecoveryPanel';
import Segmented from '../components/ui/Segmented';
import { TableSkeleton } from '../components/ui/Skeleton';
import { useSessionsStore } from '../stores/sessionsStore';
import { toast } from '../stores/toastStore';
import { formatTime } from '../utils/format';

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

const KIND_TONE: Record<string, BadgeTone> = {
  escalation: 'warning',
  customization: 'info',
  alert: 'danger',
  system: 'neutral',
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
    <div className="page-shell">
      <PageHeader
        eyebrow="告警与捞人"
        title="告警与捞人记录"
        description="汇总人工捞人、定制单转发与异常告警；点击买家可直达会话接管。"
        actions={
          <>
            <Segmented<KindFilter>
              value={kind}
              options={KIND_TABS}
              onChange={setKind}
              ariaLabel="告警类型筛选"
            />
            <Button
              variant="secondary"
              size="sm"
              loading={loading}
              icon={<Icon name="refresh" size={14} />}
              onClick={() => void load()}
            >
              {loading ? '刷新中…' : '刷新'}
            </Button>
          </>
        }
      />

      <RecoveryPanel />
      <div className="mb-2.5 flex flex-wrap items-center justify-between gap-3 text-xs text-slate-500">
        <span>
          {data
            ? `共 ${data.count} 条${data.count > data.alerts.length ? `，显示最近 ${data.alerts.length} 条` : ''}`
            : '加载中…'}
        </span>
        <div className="flex flex-wrap items-center gap-4">
          {kind === 'all' && (
            <label className="flex items-center gap-1.5">
              <input
                type="checkbox"
                className="h-3.5 w-3.5 rounded border-slate-300"
                checked={includeSystem}
                onChange={(e) => setIncludeSystem(e.target.checked)}
              />
              <span>包含系统事件</span>
            </label>
          )}
          <label className="flex items-center gap-1.5">
            <span>条数</span>
            <select
              className="input input-sm w-auto py-0.5"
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

      <Card className="min-h-0 flex-1 overflow-hidden" padded={false}>
        {!data && loading ? (
          <TableSkeleton rows={6} columns={5} />
        ) : data && data.alerts.length === 0 ? (
          <EmptyState
            icon="bell"
            title="暂无告警或捞人记录"
            description="出现需要人工接管的会话、定制单转发或异常时，会记录在这里并同步到通知群。"
          />
        ) : (
          <div className="h-full overflow-auto">
            <table className="data-table">
              <thead>
                <tr>
                  <th className="px-4 py-2.5">时间</th>
                  <th className="px-3 py-2.5">分类</th>
                  <th className="px-3 py-2.5">事件</th>
                  <th className="px-3 py-2.5">买家</th>
                  <th className="px-3 py-2.5">摘要与详情</th>
                  <th className="px-4 py-2.5">操作</th>
                </tr>
              </thead>
              <tbody>
                {data?.alerts.map((item, index) => {
                  const details = Object.entries(item.detail);
                  return (
                    <tr key={`${item.ts}-${index}`} className="align-top">
                      <td className="whitespace-nowrap px-4 py-2.5 text-xs text-slate-500">
                        {formatTime(item.ts)}
                      </td>
                      <td className="px-3 py-2.5">
                        <Badge tone={KIND_TONE[item.kind] ?? 'neutral'}>
                          {KIND_LABEL[item.kind] ?? item.kind}
                        </Badge>
                      </td>
                      <td className="px-3 py-2.5 font-mono text-xs text-slate-700">{item.event}</td>
                      <td className="px-3 py-2.5 font-mono text-xs text-slate-600">
                        {item.buyer_id || '—'}
                      </td>
                      <td className="max-w-md px-3 py-2.5 text-slate-700">
                        <div className="text-sm">{item.summary || '—'}</div>
                        {details.length > 0 && (
                          <div className="mt-1 flex flex-wrap gap-1.5">
                            {details.map(([k, v]) => (
                              <span
                                key={k}
                                className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[11px] text-slate-600"
                              >
                                {k}: {v}
                              </span>
                            ))}
                          </div>
                        )}
                      </td>
                      <td className="whitespace-nowrap px-4 py-2.5">
                        {item.buyer_id ? (
                          <Button
                            variant="secondary"
                            size="sm"
                            icon={<Icon name="arrowRight" size={13} />}
                            onClick={() => jumpToSession(item.buyer_id)}
                          >
                            查看会话
                          </Button>
                        ) : (
                          <span className="text-xs text-slate-400">—</span>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </div>
  );
}
