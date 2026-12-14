import { useCallback, useEffect, useState } from 'react';
import type { SessionView } from '../../shared/api';
import { ApiError, toUserMessage } from '../api/errors';
import { getSession, pauseSession, resumeSession } from '../api/sessions';
import { toast } from '../stores/toastStore';
import ConfirmDialog from './ConfirmDialog';
import StateBadge from './StateBadge';

type PendingAction = 'pause' | 'resume' | null;

interface SessionDetailProps {
  buyerId: string;
  /** 写操作成功后通知列表刷新 */
  onChanged(): void;
}

const ACTOR = 'desktop';

/**
 * 会话详情与人工接管。暂停 / 恢复是否允许由后端判断（409 = 当前状态不允许），
 * 前端不根据状态自行禁用按钮（AGENTS.md §11.4）。
 */
export default function SessionDetail({ buyerId, onChanged }: SessionDetailProps) {
  const [session, setSession] = useState<SessionView | null>(null);
  const [loading, setLoading] = useState(true);
  const [pending, setPending] = useState<PendingAction>(null);
  const [pauseReason, setPauseReason] = useState('');
  const [submitting, setSubmitting] = useState(false);

  const load = useCallback(
    async (signal?: AbortSignal): Promise<void> => {
      setLoading(true);
      try {
        setSession(await getSession(buyerId, signal));
      } catch (error) {
        if (error instanceof ApiError && error.kind === 'aborted') return;
        toast.error(toUserMessage(error));
      } finally {
        if (!signal?.aborted) setLoading(false);
      }
    },
    [buyerId],
  );

  useEffect(() => {
    const controller = new AbortController();
    setSession(null);
    void load(controller.signal);
    return () => controller.abort();
  }, [load]);

  const confirm = async (): Promise<void> => {
    if (!pending) return;
    setSubmitting(true);
    try {
      if (pending === 'pause') {
        const reason = pauseReason.trim() || 'manual';
        setSession(await pauseSession(buyerId, { actor: ACTOR, reason }));
        setPauseReason('');
        toast.success('已暂停自动回复，后续消息只记录不回复');
      } else {
        const result = await resumeSession(buyerId, { actor: ACTOR });
        setSession(result);
        toast.success(`已恢复自动回复，已加载暂停期间的 ${result.history.length} 条历史`);
      }
      onChanged();
    } catch (error) {
      toast.error(toUserMessage(error));
    } finally {
      setSubmitting(false);
      setPending(null);
    }
  };

  return (
    <div className="flex h-full flex-col rounded-lg border border-slate-200 bg-white">
      <div className="flex items-center justify-between border-b border-slate-100 px-4 py-3">
        <div>
          <div className="font-mono text-sm">{buyerId}</div>
          {session && (
            <div className="mt-1 flex items-center gap-2 text-xs text-slate-500">
              <StateBadge state={session.state} />
              {session.pause_reason && <span>暂停原因：{session.pause_reason}</span>}
            </div>
          )}
        </div>
        <button
          type="button"
          className="text-xs text-slate-500 hover:text-slate-900 disabled:opacity-50"
          disabled={loading}
          onClick={() => void load()}
        >
          {loading ? '加载中…' : '刷新'}
        </button>
      </div>
      <div className="flex gap-2 border-b border-slate-100 px-4 py-3">
        <button
          type="button"
          className="rounded-md bg-amber-600 px-3 py-1.5 text-sm text-white hover:bg-amber-500 disabled:opacity-50"
          disabled={submitting}
          onClick={() => setPending('pause')}
        >
          暂停自动回复
        </button>
        <button
          type="button"
          className="rounded-md bg-emerald-600 px-3 py-1.5 text-sm text-white hover:bg-emerald-500 disabled:opacity-50"
          disabled={submitting}
          onClick={() => setPending('resume')}
        >
          恢复自动回复
        </button>
      </div>
      <div className="min-h-0 flex-1 overflow-auto px-4 py-3">
        <h3 className="mb-2 text-xs font-medium text-slate-500">最近消息</h3>
        {session && session.messages.length === 0 && (
          <p className="text-sm text-slate-400">暂无消息</p>
        )}
        <ul className="space-y-2">
          {session?.messages.map((message, index) => {
            const isHuman = message.startsWith('human:');
            const isAgent = message.startsWith('agent:');
            const rowClass = isHuman
              ? 'border border-amber-200 bg-amber-50 text-amber-950'
              : isAgent
                ? 'border border-sky-100 bg-sky-50 text-slate-800'
                : 'bg-slate-50 text-slate-800';
            return (
              <li key={`${index}-${message}`} className={`rounded px-2.5 py-1.5 text-sm ${rowClass}`}>
                {message}
              </li>
            );
          })}
        </ul>
      </div>
      <ConfirmDialog
        open={pending !== null}
        title={pending === 'pause' ? '暂停自动回复？' : '恢复自动回复？'}
        confirmLabel={pending === 'pause' ? '确认暂停' : '确认恢复'}
        loading={submitting}
        onConfirm={() => void confirm()}
        onCancel={() => {
          setPending(null);
          setPauseReason('');
        }}
      >
        {pending === 'pause' ? (
          <div className="space-y-2">
            <p>暂停后该买家的新消息只记录、不自动回复，直到手动恢复。</p>
            <label className="block text-xs text-slate-600">
              暂停原因（可选，默认 manual）
              <input
                className="mt-1 w-full rounded-md border border-slate-300 px-2.5 py-1 text-sm text-slate-900"
                placeholder="例如：定制单人工沟通中"
                maxLength={100}
                value={pauseReason}
                onChange={(e) => setPauseReason(e.target.value)}
              />
            </label>
          </div>
        ) : (
          '恢复后 Agent 会先加载暂停期间的全部历史，并以最近一条真人回复为口径。'
        )}
      </ConfirmDialog>
    </div>
  );
}
