import { useCallback, useEffect, useState, type FormEvent } from 'react';
import { AUDIT_MAX_LIMIT, type AuditResponse } from '../../shared/api';
import { readAudit, type AuditQuery } from '../api/audit';
import { ApiError, toUserMessage } from '../api/errors';
import Badge from '../components/ui/Badge';
import Button from '../components/ui/Button';
import Card from '../components/ui/Card';
import EmptyState from '../components/ui/EmptyState';
import Icon from '../components/ui/Icon';
import PageHeader from '../components/ui/PageHeader';
import { TableSkeleton } from '../components/ui/Skeleton';
import { toast } from '../stores/toastStore';
import { formatTime } from '../utils/format';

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
    <div className="page-shell">
      <PageHeader
        eyebrow="通道与配置"
        title="审计日志"
        description="所有写操作与消息发送都会写入本地审计（JSONL）；这里按事件名与买家精确检索，不做数据补造。"
        actions={
          <Button
            variant="secondary"
            size="sm"
            loading={loading}
            icon={<Icon name="refresh" size={14} />}
            onClick={() => void load(query)}
          >
            {loading ? '刷新中…' : '刷新'}
          </Button>
        }
      />

      {(data?.invalid_lines ?? 0) > 0 && (
        <p role="alert" className="mb-3 text-sm text-amber-700">
          发现 {data?.invalid_lines} 行损坏或未完成的审计记录，合法记录仍可查询。原文件已保留，请核对后端日志文件。
        </p>
      )}
      <Card className="mb-4">
        <form className="flex flex-wrap items-end gap-3" onSubmit={submit}>
          <label className="flex flex-col text-xs text-slate-500">
            事件名（精确匹配）
            <input
              className="input mt-1 w-56"
              placeholder="如 session.pause"
              value={event}
              maxLength={100}
              onChange={(e) => setEvent(e.target.value)}
            />
          </label>
          <label className="flex flex-col text-xs text-slate-500">
            买家 ID
            <input
              className="input mt-1 w-48"
              value={buyerId}
              maxLength={100}
              onChange={(e) => setBuyerId(e.target.value)}
            />
          </label>
          <label className="flex flex-col text-xs text-slate-500">
            条数
            <select
              className="input mt-1 w-28"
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
          <div className="flex items-center gap-2">
            <Button type="submit" variant="primary" loading={loading}>
              {loading ? '查询中…' : '查询'}
            </Button>
            <Button
              variant="secondary"
              onClick={() => {
                setEvent('');
                setBuyerId('');
                setLimit(100);
                setQuery({ limit: 100 });
              }}
            >
              重置
            </Button>
          </div>
        </form>
      </Card>

      <div className="mb-2 flex items-center justify-between text-xs text-slate-500">
        <span>
          {data
            ? `共 ${data.count} 条${data.count > data.entries.length ? `，显示最近 ${data.entries.length} 条` : ''}`
            : '加载中…'}
        </span>
        <span className="hidden items-center gap-1 sm:flex">
          <Icon name="shield" size={12} />
          只读，不可在此修改审计
        </span>
      </div>

      <Card className="min-h-0 flex-1 overflow-hidden" padded={false}>
        {!data && loading ? (
          <TableSkeleton rows={8} columns={5} />
        ) : data && data.entries.length === 0 ? (
          <EmptyState
            icon="shield"
            title="没有符合条件的审计记录"
            description="调整事件名或买家 ID 后重试；清空筛选可查看最近记录。"
          />
        ) : (
          <div className="h-full overflow-auto">
            <table className="data-table">
              <thead>
                <tr>
                  <th className="px-4 py-2.5">时间</th>
                  <th className="px-3 py-2.5">事件</th>
                  <th className="px-3 py-2.5">操作方</th>
                  <th className="px-3 py-2.5">对象</th>
                  <th className="px-3 py-2.5">摘要</th>
                  <th className="px-4 py-2.5">结果</th>
                </tr>
              </thead>
              <tbody>
                {data?.entries.map((entry, index) => (
                  <tr key={`${entry.ts}-${index}`} className="align-top">
                    <td className="whitespace-nowrap px-4 py-2.5 text-xs text-slate-500">
                      {formatTime(entry.ts)}
                    </td>
                    <td className="px-3 py-2.5 font-mono text-xs text-slate-700">{entry.event}</td>
                    <td className="px-3 py-2.5 text-xs">{entry.actor}</td>
                    <td className="px-3 py-2.5 font-mono text-xs">{entry.target || '—'}</td>
                    <td className="max-w-md px-3 py-2.5 text-sm text-slate-600">
                      {entry.summary || '—'}
                    </td>
                    <td className="px-4 py-2.5">
                      <Badge
                        tone={
                          entry.result === 'ok'
                            ? 'success'
                            : entry.result === 'partial'
                              ? 'warning'
                              : 'danger'
                        }
                      >
                        {entry.result}
                      </Badge>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </div>
  );
}
