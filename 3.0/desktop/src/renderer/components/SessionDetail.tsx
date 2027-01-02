import { useCallback, useEffect, useRef, useState } from 'react';
import { usePolling } from '../hooks/usePolling';
import type { SessionView } from '../../shared/api';
import { resolveMediaUrl } from '../api/client';
import { ApiError, toUserMessage } from '../api/errors';
import { getSession, pauseSession, resumeSession } from '../api/sessions';
import { toast } from '../stores/toastStore';
import { formatTime } from '../utils/format';
import ConfirmDialog from './ConfirmDialog';
import AgentTracePanel from './AgentTracePanel';
import StateBadge from './StateBadge';
import Button from './ui/Button';
import Icon from './ui/Icon';
import { StatusDot } from './ui/Badge';

type PendingAction = 'pause' | 'resume' | null;

interface SessionDetailProps {
  buyerId: string;
  /** 写操作成功后通知列表刷新 */
  onChanged(): void;
}

const ACTOR = 'desktop';

const ROLE_LABEL: Record<string, string> = {
  buyer: '买家',
  agent: '助手',
  human: '人工',
};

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
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const requestVersion = useRef(0);
  const activeBuyer = useRef(buyerId);
  const loadedBuyer = useRef<string | null>(null);
  activeBuyer.current = buyerId;

  const load = useCallback(
    async (signal?: AbortSignal, manual = false): Promise<void> => {
      const version = ++requestVersion.current;
      if (manual || loadedBuyer.current !== buyerId) setLoading(true);
      try {
        const result = await getSession(buyerId, signal);
        if (
          !signal?.aborted &&
          version === requestVersion.current &&
          activeBuyer.current === buyerId
        ) {
          loadedBuyer.current = buyerId;
          setSession(result);
        }
      } catch (error) {
        if (error instanceof ApiError && error.kind === 'aborted') return;
        if (version !== requestVersion.current || activeBuyer.current !== buyerId) return;
        toast.error(toUserMessage(error));
      } finally {
        if (!signal?.aborted && version === requestVersion.current) setLoading(false);
      }
    },
    [buyerId],
  );

  useEffect(() => {
    setSession(null);
    setPending(null);
    setPreviewUrl(null);
    loadedBuyer.current = null;
  }, [buyerId]);

  usePolling(load, 5000, buyerId);

  const confirm = async (): Promise<void> => {
    if (!pending) return;
    setSubmitting(true);
    requestVersion.current += 1;
    try {
      if (pending === 'pause') {
        const reason = pauseReason.trim() || 'manual';
        const result = await pauseSession(buyerId, { actor: ACTOR, reason });
        requestVersion.current += 1;
        if (activeBuyer.current !== buyerId) return;
        setSession(result);
        setPauseReason('');
        toast.success('已暂停自动回复，后续消息只记录不回复');
      } else {
        const result = await resumeSession(buyerId, { actor: ACTOR });
        requestVersion.current += 1;
        if (activeBuyer.current !== buyerId) return;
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
    <div className="flex h-full flex-col overflow-hidden rounded-xl border border-slate-200 bg-white shadow-card">
      <div className="flex items-start justify-between gap-2 border-b border-slate-100 px-4 py-3.5">
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <div className="truncate text-sm font-semibold text-slate-900">
              {session?.buyer_nick || buyerId}
            </div>
            <StatusDot
              tone={
                session?.state === 'auto'
                  ? 'success'
                  : session?.state === 'paused'
                    ? 'warning'
                    : 'neutral'
              }
              label={session ? `会话状态 ${session.state}` : '会话状态未知'}
            />
          </div>
          {session?.buyer_nick && (
            <div className="truncate font-mono text-xs text-slate-400">{buyerId}</div>
          )}
          {session && (
            <div className="mt-1.5 flex flex-wrap items-center gap-1.5 text-xs text-slate-500">
              <StateBadge state={session.state} />
              {session.pause_reason && <span>暂停原因：{session.pause_reason}</span>}
              {session.item_ids &&
                session.item_ids.map((iid) => (
                  <span
                    key={iid}
                    className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[11px] text-slate-600"
                  >
                    商品 {iid}
                  </span>
                ))}
            </div>
          )}
        </div>
        <button
          type="button"
          aria-label="刷新会话详情"
          className="btn btn-ghost btn-sm shrink-0"
          disabled={loading}
          onClick={() => void load(undefined, true)}
        >
          <Icon name="refresh" size={14} className={loading ? 'animate-spin' : undefined} />
          {loading ? '加载中…' : '刷新'}
        </button>
      </div>

      <div className="flex gap-2 border-b border-slate-100 px-4 py-3">
        <Button
          variant="brand"
          size="sm"
          icon={<Icon name="pause" size={14} />}
          disabled={submitting}
          onClick={() => setPending('pause')}
        >
          暂停自动回复
        </Button>
        <Button
          variant="secondary"
          size="sm"
          icon={<Icon name="play" size={14} />}
          disabled={submitting}
          onClick={() => setPending('resume')}
        >
          恢复自动回复
        </Button>
      </div>

      <div className="min-h-0 flex-1 overflow-auto px-4 py-3">
        <h3 className="mb-2 text-[11px] font-medium uppercase tracking-wide text-slate-400">
          最近消息
        </h3>
        {session && session.messages.length === 0 && (
          <p className="py-6 text-center text-sm text-slate-400">暂无消息</p>
        )}
        {session?.rich_messages && session.rich_messages.length > 0 ? (
          <ul className="space-y-2">
            {session.rich_messages.map((msg, index) => {
              const isHuman = msg.role === 'human';
              const isAgent = msg.role === 'agent';
              const rowClass = isHuman
                ? 'border border-amber-200 bg-amber-50 text-amber-950'
                : isAgent
                  ? 'border border-sky-100 bg-sky-50 text-slate-800'
                  : 'border border-slate-100 bg-slate-50 text-slate-800';
              return (
                <li
                  key={`${msg.msg_id ?? index}-${index}`}
                  className={`rounded-lg px-2.5 py-2 text-sm ${rowClass}`}
                >
                  <div className="mb-0.5 flex items-center justify-between text-[11px] text-slate-500">
                    <span>{ROLE_LABEL[msg.role] ?? msg.role}</span>
                    <span>{msg.ts ? formatTime(msg.ts) : ''}</span>
                  </div>
                  <div className="whitespace-pre-wrap break-words">{msg.text}</div>
                  {msg.image_urls.length > 0 && (
                    <div className="mt-1.5 flex flex-wrap gap-1.5">
                      {msg.image_urls.map((url, idx) => {
                        const resolved = resolveMediaUrl(url);
                        return (
                          <button
                            key={`${url}-${idx}`}
                            type="button"
                            className="overflow-hidden rounded-md border border-slate-200 bg-white"
                            onClick={() => setPreviewUrl(resolved)}
                          >
                            <img
                              src={resolved}
                              alt={`消息图片 ${idx + 1}`}
                              className="h-14 w-14 object-cover"
                            />
                          </button>
                        );
                      })}
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
        ) : (
          <ul className="space-y-2">
            {session?.messages.map((message, index) => {
              const isHuman = message.startsWith('human:');
              const isAgent = message.startsWith('agent:');
              const rowClass = isHuman
                ? 'border border-amber-200 bg-amber-50 text-amber-950'
                : isAgent
                  ? 'border border-sky-100 bg-sky-50 text-slate-800'
                  : 'border border-slate-100 bg-slate-50 text-slate-800';
              return (
                <li
                  key={`${index}-${message}`}
                  className={`rounded-lg px-2.5 py-2 text-sm ${rowClass}`}
                >
                  {message}
                </li>
              );
            })}
          </ul>
        )}
      </div>

      <AgentTracePanel umo={`xianyu_default:buyer:${buyerId}`} />

      {previewUrl && (
        <div
          role="dialog"
          aria-label="图片预览"
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-6"
          onClick={() => setPreviewUrl(null)}
        >
          <div
            className="max-h-full max-w-2xl rounded-xl bg-white p-3 shadow-xl"
            onClick={(e) => e.stopPropagation()}
          >
            <img
              src={previewUrl}
              alt="消息大图"
              className="max-h-[70vh] max-w-full rounded-lg object-contain"
            />
            <div className="mt-2 flex justify-end">
              <Button size="sm" variant="primary" onClick={() => setPreviewUrl(null)}>
                关闭预览
              </Button>
            </div>
          </div>
        </div>
      )}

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
                className="input mt-1"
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
