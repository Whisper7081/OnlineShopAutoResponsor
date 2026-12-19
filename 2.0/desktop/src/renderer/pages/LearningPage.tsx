import { useCallback, useEffect, useState } from 'react';
import type { PlaybookEntryView, ProfileView, SummaryFileView } from '../../shared/api';
import { ApiError, toUserMessage } from '../api/errors';
import {
  deleteProfile,
  listPlaybook,
  listProfiles,
  listSummaries,
  markProfileReceived,
  triggerSummarize,
} from '../api/learning';
import BuyerRecordPanel from '../components/BuyerRecordPanel';
import ConfirmDialog from '../components/ConfirmDialog';
import { toast } from '../stores/toastStore';
import { cn, formatTime } from '../utils/format';

type LearningTab = 'profiles' | 'summaries' | 'playbook';

const TABS: Array<{ id: LearningTab; label: string }> = [
  { id: 'profiles', label: '客户档案' },
  { id: 'summaries', label: '每日总结' },
  { id: 'playbook', label: '话术库' },
];

type PendingProfileAction =
  | { kind: 'received'; profile: ProfileView }
  | { kind: 'delete'; profile: ProfileView }
  | { kind: 'summarize' }
  | null;

/**
 * 页面 6：客户档案与每日总结（AGENTS.md §11.5 / §6）
 * - 客户档案：展示已确认收货天数与「可删除」提示，删除必须由人工选择触发，绝不自动清理；
 * - 每日总结：只从本地互动流水聚合，支持查看历史与手动触发一次；
 * - 话术库：查看从历史总结提炼的话术条目。
 */
export default function LearningPage() {
  const [tab, setTab] = useState<LearningTab>('profiles');
  const [disabledHint, setDisabledHint] = useState(false);
  const [loading, setLoading] = useState(false);

  const [profiles, setProfiles] = useState<ProfileView[]>([]);
  const [search, setSearch] = useState('');
  const [selectedBuyerId, setSelectedBuyerId] = useState<string | null>(null);
  const [summaries, setSummaries] = useState<SummaryFileView[]>([]);
  const [selectedDay, setSelectedDay] = useState<string | null>(null);
  const [summarizeDay, setSummarizeDay] = useState('');
  const [playbook, setPlaybook] = useState<PlaybookEntryView[]>([]);

  const [pending, setPending] = useState<PendingProfileAction>(null);
  const [submitting, setSubmitting] = useState(false);

  const trimmedSearch = search.trim();

  const loadTab = useCallback(
    async (target: LearningTab, signal?: AbortSignal): Promise<void> => {
      setLoading(true);
      setDisabledHint(false);
      try {
        if (target === 'profiles') {
          const res = await listProfiles(trimmedSearch || undefined, signal);
          setProfiles(res.profiles);
        } else if (target === 'summaries') {
          const res = await listSummaries(30, signal);
          setSummaries(res.summaries);
          setSelectedDay((prev) =>
            prev && res.summaries.some((s) => s.date === prev)
              ? prev
              : (res.summaries[0]?.date ?? null),
          );
        } else {
          const res = await listPlaybook(signal);
          setPlaybook(res.entries);
        }
      } catch (error) {
        if (error instanceof ApiError && error.kind === 'aborted') return;
        if (error instanceof ApiError && error.status === 503) {
          setDisabledHint(true);
        } else {
          toast.error(toUserMessage(error));
        }
      } finally {
        if (!signal?.aborted) setLoading(false);
      }
    },
    [trimmedSearch],
  );

  useEffect(() => {
    const controller = new AbortController();
    void loadTab(tab, controller.signal);
    return () => controller.abort();
  }, [tab, loadTab]);

  const confirmAction = async (): Promise<void> => {
    if (!pending) return;
    setSubmitting(true);
    try {
      if (pending.kind === 'received') {
        const updated = await markProfileReceived(pending.profile.buyer_id);
        setProfiles((prev) =>
          prev.map((item) => (item.buyer_id === updated.buyer_id ? updated : item)),
        );
        toast.success('已标记为确认收货');
      } else if (pending.kind === 'delete') {
        await deleteProfile(pending.profile.buyer_id);
        setProfiles((prev) => prev.filter((item) => item.buyer_id !== pending.profile.buyer_id));
        if (selectedBuyerId === pending.profile.buyer_id) {
          setSelectedBuyerId(null);
        }
        toast.success('客户档案已删除');
      } else {
        const res = await triggerSummarize(summarizeDay || undefined);
        toast.success(`已生成 ${res.date} 每日总结（新增话术 ${res.playbook_added} 条）`);
        setSummarizeDay('');
        await loadTab('summaries');
      }
    } catch (error) {
      toast.error(toUserMessage(error));
    } finally {
      setSubmitting(false);
      setPending(null);
    }
  };

  const activeSummary = summaries.find((s) => s.date === selectedDay) ?? null;

  return (
    <div className="flex h-full flex-col">
      <header className="mb-3 flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-lg font-semibold">客户档案与每日总结</h1>
          <p className="text-xs text-slate-500">
            数据仅存储在本地目录；客户档案删除需人工确认触发，每日总结由本地互动流水聚合。
          </p>
        </div>
        <button
          type="button"
          className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs text-slate-700 hover:bg-slate-50 disabled:opacity-50"
          disabled={loading}
          onClick={() => void loadTab(tab)}
        >
          {loading ? '刷新中…' : '刷新'}
        </button>
      </header>

      <div className="mb-4 flex gap-1 border-b border-slate-200" role="tablist" aria-label="学习模块视图">
        {TABS.map((item) => (
          <button
            key={item.id}
            type="button"
            role="tab"
            aria-selected={tab === item.id}
            className={cn(
              'border-b-2 px-4 py-2 text-sm',
              tab === item.id
                ? 'border-slate-900 font-medium text-slate-900'
                : 'border-transparent text-slate-500 hover:text-slate-800',
            )}
            onClick={() => setTab(item.id)}
          >
            {item.label}
          </button>
        ))}
      </div>

      {disabledHint ? (
        <div className="rounded-lg border border-amber-200 bg-amber-50 p-5 text-sm text-amber-900">
          本地学习模块当前未启用。请前往「系统设置 → 通用配置」开启「启用本地学习」并重启后端。
        </div>
      ) : (
        <div className="min-h-0 flex-1 overflow-auto">
          {tab === 'profiles' && (
            <div className="flex h-full gap-4">
              <div className="flex min-w-0 flex-1 flex-col">
                <div className="mb-3 flex items-center justify-between gap-2">
                  <input
                    type="search"
                    aria-label="搜索客户档案"
                    placeholder="搜索买家昵称、ID、商品或订单关键词…"
                    value={search}
                    onChange={(e) => setSearch(e.target.value)}
                    className="w-72 rounded-md border border-slate-300 bg-white px-3 py-1.5 text-sm text-slate-900 placeholder:text-slate-400"
                  />
                  <span className="text-xs text-slate-500">
                    共 {profiles.length} 位客户 · 点击行查看商品、订单、图片与聊天
                  </span>
                </div>
                <div className="min-h-0 flex-1 overflow-auto rounded-lg border border-slate-200 bg-white">
                  <table className="w-full text-left text-sm">
                    <thead className="sticky top-0 bg-slate-50 text-xs text-slate-500">
                      <tr>
                        <th className="px-3 py-2">买家</th>
                        <th className="px-3 py-2">互动统计</th>
                        <th className="px-3 py-2">商品 / 订单 / 图片</th>
                        <th className="px-3 py-2">要点</th>
                        <th className="px-3 py-2">收货状态</th>
                        <th className="px-3 py-2">最近活跃</th>
                        <th className="px-3 py-2">操作</th>
                      </tr>
                    </thead>
                    <tbody>
                      {profiles.map((profile) => (
                        <tr
                          key={profile.buyer_id}
                          className={cn(
                            'cursor-pointer border-t border-slate-100 align-top hover:bg-slate-50',
                            selectedBuyerId === profile.buyer_id && 'bg-sky-50',
                          )}
                          onClick={() => setSelectedBuyerId(profile.buyer_id)}
                        >
                          <td className="px-3 py-2">
                            <div className="text-sm font-medium text-slate-900">
                              {profile.nick || profile.buyer_id}
                            </div>
                            <div className="font-mono text-xs text-slate-400">
                              {profile.buyer_id}
                            </div>
                          </td>
                          <td className="whitespace-nowrap px-3 py-2 text-xs text-slate-600">
                            消息 {profile.message_count} · 定制 {profile.customizations} · 真人{' '}
                            {profile.human_replies}
                          </td>
                          <td className="whitespace-nowrap px-3 py-2 text-xs text-slate-600">
                            商品 {profile.item_ids?.length ?? 0} · 订单 {profile.order_count ?? 0} ·
                            图片 {profile.image_count ?? 0}
                          </td>
                          <td className="max-w-xs px-3 py-2">
                            {profile.key_points.length > 0 ? (
                              <div className="flex flex-wrap gap-1">
                                {profile.key_points.map((point, idx) => (
                                  <span
                                    key={`${point}-${idx}`}
                                    className="rounded bg-slate-100 px-1.5 py-0.5 text-xs text-slate-700"
                                  >
                                    {point}
                                  </span>
                                ))}
                              </div>
                            ) : (
                              <span className="text-xs text-slate-400">—</span>
                            )}
                          </td>
                          <td className="whitespace-nowrap px-3 py-2 text-xs">
                            {profile.received_at ? (
                              <div className="space-y-1">
                                <span className="inline-block rounded bg-emerald-100 px-2 py-0.5 text-emerald-800">
                                  已收货 {profile.days_since_received ?? 0} 天
                                </span>
                                {profile.deletable && (
                                  <div className="text-amber-700">满 7 天 · 可人工清理</div>
                                )}
                              </div>
                            ) : (
                              <span className="text-slate-400">未标记收货</span>
                            )}
                          </td>
                          <td className="whitespace-nowrap px-3 py-2 text-xs text-slate-500">
                            {profile.last_seen ? formatTime(profile.last_seen) : '—'}
                          </td>
                          <td
                            className="whitespace-nowrap px-3 py-2"
                            onClick={(e) => e.stopPropagation()}
                          >
                            <div className="flex gap-1.5">
                              <button
                                type="button"
                                className="rounded border border-sky-200 px-2 py-0.5 text-xs text-sky-700 hover:bg-sky-50"
                                onClick={() => setSelectedBuyerId(profile.buyer_id)}
                              >
                                查看记录
                              </button>
                              {!profile.received_at && (
                                <button
                                  type="button"
                                  className="rounded border border-slate-300 px-2 py-0.5 text-xs text-slate-700 hover:bg-slate-50"
                                  onClick={() => setPending({ kind: 'received', profile })}
                                >
                                  标记已收货
                                </button>
                              )}
                              <button
                                type="button"
                                className="rounded border border-rose-200 px-2 py-0.5 text-xs text-rose-700 hover:bg-rose-50"
                                onClick={() => setPending({ kind: 'delete', profile })}
                              >
                                删除档案
                              </button>
                            </div>
                          </td>
                        </tr>
                      ))}
                      {!loading && profiles.length === 0 && (
                        <tr>
                          <td colSpan={7} className="px-3 py-8 text-center text-slate-400">
                            暂无客户档案
                          </td>
                        </tr>
                      )}
                    </tbody>
                  </table>
                </div>
              </div>
              {selectedBuyerId && (
                <aside className="w-[420px] shrink-0">
                  <BuyerRecordPanel
                    buyerId={selectedBuyerId}
                    onClose={() => setSelectedBuyerId(null)}
                  />
                </aside>
              )}
            </div>
          )}

          {tab === 'summaries' && (
            <div className="flex h-full flex-col gap-3">
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-200 bg-white px-4 py-3">
                <span className="text-xs text-slate-500">
                  按日期查看本地每日总结，或手动触发一次立即汇总。
                </span>
                <div className="flex items-center gap-2">
                  <input
                    aria-label="总结日期"
                    className="w-36 rounded-md border border-slate-300 px-2 py-1 text-xs text-slate-900"
                    placeholder="YYYY-MM-DD 留空默认今天"
                    value={summarizeDay}
                    onChange={(e) => setSummarizeDay(e.target.value)}
                  />
                  <button
                    type="button"
                    className="rounded-md bg-slate-900 px-3 py-1 text-xs text-white hover:bg-slate-700 disabled:opacity-50"
                    disabled={submitting}
                    onClick={() => setPending({ kind: 'summarize' })}
                  >
                    立即生成总结
                  </button>
                </div>
              </div>

              <div className="flex min-h-0 flex-1 gap-4">
                <div className="w-48 shrink-0 overflow-auto rounded-lg border border-slate-200 bg-white p-2">
                  {summaries.map((item) => (
                    <button
                      key={item.date}
                      type="button"
                      className={cn(
                        'mb-1 w-full rounded px-3 py-1.5 text-left font-mono text-xs',
                        selectedDay === item.date
                          ? 'bg-slate-900 text-white'
                          : 'text-slate-700 hover:bg-slate-100',
                      )}
                      onClick={() => setSelectedDay(item.date)}
                    >
                      {item.date}
                    </button>
                  ))}
                  {!loading && summaries.length === 0 && (
                    <p className="p-3 text-center text-xs text-slate-400">暂无总结</p>
                  )}
                </div>
                <div className="min-w-0 flex-1 overflow-auto rounded-lg border border-slate-200 bg-white p-4">
                  {activeSummary ? (
                    <article>
                      <h2 className="mb-2 font-mono text-sm font-semibold text-slate-800">
                        {activeSummary.date}
                      </h2>
                      <pre className="whitespace-pre-wrap font-sans text-sm leading-relaxed text-slate-700">
                        {activeSummary.content}
                      </pre>
                    </article>
                  ) : (
                    <p className="text-sm text-slate-400">选择左侧日期查看每日总结内容</p>
                  )}
                </div>
              </div>
            </div>
          )}

          {tab === 'playbook' && (
            <div className="rounded-lg border border-slate-200 bg-white">
              <table className="w-full text-left text-sm">
                <thead className="sticky top-0 bg-slate-50 text-xs text-slate-500">
                  <tr>
                    <th className="px-3 py-2">触发场景</th>
                    <th className="px-3 py-2">参考话术</th>
                    <th className="px-3 py-2">来源</th>
                    <th className="px-3 py-2">命中次数</th>
                    <th className="px-3 py-2">创建时间</th>
                  </tr>
                </thead>
                <tbody>
                  {playbook.map((entry) => (
                    <tr key={entry.entry_id} className="border-t border-slate-100 align-top">
                      <td className="px-3 py-2 font-medium text-slate-800">{entry.trigger}</td>
                      <td className="max-w-md px-3 py-2 text-slate-700">{entry.reply}</td>
                      <td className="px-3 py-2 text-xs text-slate-500">{entry.source || '—'}</td>
                      <td className="px-3 py-2 text-xs">{entry.hits}</td>
                      <td className="whitespace-nowrap px-3 py-2 text-xs text-slate-500">
                        {entry.created_at ? formatTime(entry.created_at) : '—'}
                      </td>
                    </tr>
                  ))}
                  {!loading && playbook.length === 0 && (
                    <tr>
                      <td colSpan={5} className="px-3 py-8 text-center text-slate-400">
                        话术库暂无条目
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      <ConfirmDialog
        open={pending !== null}
        title={
          pending?.kind === 'delete'
            ? '删除客户档案？'
            : pending?.kind === 'received'
              ? '标记为已确认收货？'
              : '立即生成每日总结？'
        }
        confirmLabel={
          pending?.kind === 'delete'
            ? '确认删除'
            : pending?.kind === 'received'
              ? '确认标记'
              : '确认生成'
        }
        loading={submitting}
        onConfirm={() => void confirmAction()}
        onCancel={() => setPending(null)}
      >
        {pending?.kind === 'delete'
          ? `将删除买家 ${pending.profile.buyer_id} 的本地档案，历史每日总结与话术库不受影响。`
          : pending?.kind === 'received'
            ? `标记买家 ${pending.profile.buyer_id} 已确认收货后，系统将开始记录已收货天数（满 7 天提示可清理）。`
            : '将基于本地互动流水调用模型生成一次总结并更新话术库。'}
      </ConfirmDialog>
    </div>
  );
}
