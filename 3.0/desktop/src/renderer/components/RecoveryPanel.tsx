import { useCallback, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import type { RecoveryJob } from '../../shared/api';
import { listRecovery, resolveRecovery, retryNotification } from '../api/recovery';
import { toUserMessage } from '../api/errors';
import { usePolling } from '../hooks/usePolling';
import { useSessionsStore } from '../stores/sessionsStore';
import { toast } from '../stores/toastStore';
import Button from './ui/Button';
import Card from './ui/Card';
import ConfirmDialog from './ConfirmDialog';

const KIND_LABEL: Record<string, string> = {
  turn: '回复处理',
  text: '文本投递',
  image: '图片投递',
  fallback: '转人工提示',
  notice: '运营通知',
};

const STATE_LABEL: Record<string, string> = {
  unknown: '结果待核对',
  pending: '等待处理',
  processing: '处理中',
  sending: '处理中',
};

const REASON_LABEL: Record<string, string> = {
  send_unconfirmed: '发送结果未知',
  image_unconfirmed: '图片发送结果未知',
  notification_unconfirmed: '运营通知未确认',
  state_changed: '会话状态已变化',
  processing_failed: '回复处理异常',
  delivery_recovery: '服务恢复后暂停核对',
  turn_timeout: '处理超时',
};

const ACTIVE_STATES = new Set(['processing', 'sending']);

export default function RecoveryPanel() {
  const navigate = useNavigate();
  const selectSession = useSessionsStore((state) => state.select);
  const [jobs, setJobs] = useState<RecoveryJob[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [loaded, setLoaded] = useState(false);
  const [pending, setPending] = useState<{
    job: RecoveryJob;
    action: 'confirmed' | 'cancelled';
  } | null>(null);
  const load = useCallback(async (signal?: AbortSignal) => {
    try {
      const result = await listRecovery(signal);
      if (!signal?.aborted) {
        setJobs(result.jobs);
        setError(null);
        setLoaded(true);
      }
    } catch (failure) {
      if (!signal?.aborted) setError(toUserMessage(failure));
    }
  }, []);
  usePolling(load, 10_000, 'recovery');

  const openSession = (buyerId: string): void => {
    selectSession(buyerId);
    navigate('/sessions');
  };

  const resolve = async () => {
    if (!pending) return;
    setBusy(true);
    try {
      await resolveRecovery(pending.job.id, pending.action);
      await load();
      toast.success('核对结果已记录，会话保持暂停；请在会话页手动恢复');
      setPending(null);
    } catch (failure) {
      toast.error(toUserMessage(failure));
    } finally {
      setBusy(false);
    }
  };

  const retry = async (job: RecoveryJob) => {
    setBusy(true);
    try {
      const result = await retryNotification(job.id);
      toast.info(result.state === 'confirmed' ? '通知已送达' : '通知尚未确认，请人工处理');
      await load();
    } catch (failure) {
      toast.error(toUserMessage(failure));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Card className="mb-4" title={'待核对与通知补偿（' + jobs.length + '）'}>
      <p className="mb-2 text-xs text-slate-500">
        请在闲鱼核对实际发送结果，再记录处理结论。确认后可到会话页恢复自动回复。
      </p>
      {error && (
        <p role="alert" className="text-sm text-red-600">
          {error}
        </p>
      )}
      {loaded && jobs.length === 0 && !error && (
        <p className="text-sm text-slate-500">暂无待处理任务</p>
      )}
      <ul className="max-h-64 space-y-2 overflow-auto">
        {jobs.map((job) => (
          <li
            key={job.id}
            className="flex flex-wrap items-center justify-between gap-2 rounded border border-slate-200 p-2 text-xs"
          >
            <span className="min-w-0 break-all">
              {job.buyer_id} · {KIND_LABEL[job.kind] ?? job.kind} ·{' '}
              {STATE_LABEL[job.state] ?? job.state}
              {job.reason && ` · ${REASON_LABEL[job.reason] ?? job.reason}`}
              {job.kind === 'notice' ? ' · 已尝试 ' + job.attempts + '/3 次' : ''}
            </span>
            <div className="flex flex-wrap gap-2">
              <Button size="sm" variant="secondary" onClick={() => openSession(job.buyer_id)}>
                查看会话
              </Button>
              {job.kind === 'notice' &&
                job.attempts < 3 &&
                ['pending', 'unknown'].includes(job.state) && (
                  <Button size="sm" disabled={busy} onClick={() => void retry(job)}>
                    补发通知
                  </Button>
                )}
              <Button
                size="sm"
                disabled={busy || ACTIVE_STATES.has(job.state)}
                onClick={() => setPending({ job, action: 'confirmed' })}
              >
                已核实送达
              </Button>
              <Button
                size="sm"
                variant="secondary"
                disabled={busy || ACTIVE_STATES.has(job.state)}
                onClick={() => setPending({ job, action: 'cancelled' })}
              >
                转为人工处理
              </Button>
            </div>
          </li>
        ))}
      </ul>
      <ConfirmDialog
        open={pending !== null}
        title="记录核对结果？"
        confirmLabel="确认记录"
        loading={busy}
        onConfirm={() => void resolve()}
        onCancel={() => setPending(null)}
      >
        {pending?.action === 'confirmed'
          ? '请确认已在平台核实消息或通知送达。'
          : '该任务将结束自动补偿，后续由你人工处理。'}
      </ConfirmDialog>
    </Card>
  );
}
