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
import Badge from '../components/ui/Badge';
import Button from '../components/ui/Button';
import Card from '../components/ui/Card';
import EmptyState from '../components/ui/EmptyState';
import Icon from '../components/ui/Icon';
import PageHeader from '../components/ui/PageHeader';
import Segmented from '../components/ui/Segmented';
import { TableSkeleton } from '../components/ui/Skeleton';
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

function ProfileKeyPoints({ points }: { points: string[] }) {
  const [expanded, setExpanded] = useState(false);

  if (points.length === 0) return <span className="text-xs text-slate-400">—</span>;

  return (
    <div className="min-w-0">
      <ul className="space-y-1.5">
        {(expanded ? points : points.slice(0, 3)).map((point, idx) => (
          <li
            key={`${point}-${idx}`}
            className="rounded-md bg-slate-100 px-2 py-1 text-xs leading-5 text-slate-700"
          >
            <p
              className={cn(
                'whitespace-pre-wrap [overflow-wrap:anywhere]',
                !expanded && 'line-clamp-2',
              )}
              title={expanded ? undefined : point}
            >
              {point}
            </p>
          </li>
        ))}
      </ul>
      <button
        type="button"
        aria-expanded={expanded}
        className="mt-1.5 rounded text-xs font-medium text-accent-700 hover:text-accent-600 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent-500"
        onClick={(event) => {
          event.stopPropagation();
          setExpanded((value) => !value);
        }}
      >
        {expanded ? '收起要点' : `展开全部要点（${points.length}）`}
      </button>
    </div>
  );
}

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
    <div className="page-shell">
      <PageHeader
        eyebrow="档案与总结"
        title="客户档案与每日总结"
        description="数据仅存储在本地目录；客户档案删除需人工确认触发，每日总结由本地互动流水聚合。"
        actions={
          <Button
            variant="secondary"
            size="sm"
            loading={loading}
            icon={<Icon name="refresh" size={14} />}
            onClick={() => void loadTab(tab)}
          >
            {loading ? '刷新中…' : '刷新'}
          </Button>
        }
      />

      <div className="mb-4 flex shrink-0 items-center gap-2 overflow-x-auto">
        <Segmented<LearningTab>
          value={tab}
          options={TABS.map((item) => ({ value: item.id, label: item.label }))}
          onChange={setTab}
          ariaLabel="学习模块视图"
        />
        <span className="ml-auto hidden text-xs text-slate-500 sm:block">
          {tab === 'profiles' && '点击行查看商品、订单、图片与聊天'}
          {tab === 'summaries' && '按日期查看本地每日总结'}
          {tab === 'playbook' && '从人工回复与每日总结沉淀'}
        </span>
      </div>

      {disabledHint ? (
        <Card>
          <div className="flex items-start gap-3 rounded-lg border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900">
            <Icon name="alert" size={18} className="mt-0.5" />
            <p className="leading-relaxed">
              本地学习模块当前未启用。请前往「系统设置 → 通用配置」开启「启用本地学习」并重启后端。
            </p>
          </div>
        </Card>
      ) : (
        <div className="min-h-0 flex-1 overflow-hidden">
          {tab === 'profiles' && (
            <div className="flex h-full min-h-0 min-w-0 flex-col gap-4 2xl:flex-row">
              <div className="flex min-h-0 min-w-0 flex-1 flex-col">
                <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2">
                  <label className="relative block">
                    <Icon
                      name="search"
                      size={15}
                      className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-slate-400"
                    />
                    <input
                      type="search"
                      aria-label="搜索客户档案"
                      placeholder="搜索买家昵称、ID、商品或订单关键词…"
                      value={search}
                      onChange={(e) => setSearch(e.target.value)}
                      className="input w-72 pl-8"
                    />
                  </label>
                  <span className="text-xs text-slate-500">
                    共 {profiles.length} 位客户 · 点击行查看商品、订单、图片与聊天
                  </span>
                </div>

                <Card className="min-h-0 flex-1 overflow-hidden" padded={false}>
                  {loading && profiles.length === 0 ? (
                    <TableSkeleton rows={6} columns={5} />
                  ) : profiles.length === 0 ? (
                    <EmptyState
                      icon="users"
                      title="暂无客户档案"
                      description="收到买家消息并产生互动后，会自动生成本地客户档案。"
                    />
                  ) : (
                    <div
                      className="h-full overflow-auto"
                      role="region"
                      aria-label="客户档案列表，可横向滚动"
                      tabIndex={0}
                    >
                      <table className="data-table min-w-[1040px] table-fixed">
                        <colgroup>
                          <col className="w-[152px]" />
                          <col className="w-[120px]" />
                          <col className="w-[128px]" />
                          <col />
                          <col className="w-[128px]" />
                          <col className="w-[152px]" />
                          <col className="w-[144px]" />
                        </colgroup>
                        <thead>
                          <tr>
                            <th className="px-4 py-2.5">买家</th>
                            <th className="px-3 py-2.5">互动统计</th>
                            <th className="px-3 py-2.5">商品 / 订单 / 图片</th>
                            <th className="px-3 py-2.5">要点</th>
                            <th className="px-3 py-2.5">收货状态</th>
                            <th className="px-3 py-2.5">最近活跃</th>
                            <th className="px-4 py-2.5">操作</th>
                          </tr>
                        </thead>
                        <tbody>
                          {profiles.map((profile) => (
                            <tr
                              key={profile.buyer_id}
                              data-selected={selectedBuyerId === profile.buyer_id}
                              className="cursor-pointer align-top"
                              onClick={() => setSelectedBuyerId(profile.buyer_id)}
                            >
                              <td className="px-4 py-2.5">
                                <div className="break-words text-sm font-medium text-slate-900 [overflow-wrap:anywhere]">
                                  {profile.nick || profile.buyer_id}
                                </div>
                                {profile.nick && (
                                  <div className="break-all font-mono text-xs text-slate-400">
                                    {profile.buyer_id}
                                  </div>
                                )}
                              </td>
                              <td className="px-3 py-2.5 text-xs leading-5 text-slate-600">
                                <div>消息 {profile.message_count}</div>
                                <div>定制 {profile.customizations}</div>
                                <div>真人 {profile.human_replies}</div>
                              </td>
                              <td className="px-3 py-2.5 text-xs leading-5 text-slate-600">
                                <div>商品 {profile.item_ids?.length ?? 0}</div>
                                <div>订单 {profile.order_count ?? 0}</div>
                                <div>图片 {profile.image_count ?? 0}</div>
                              </td>
                              <td className="px-3 py-2.5">
                                <ProfileKeyPoints points={profile.key_points} />
                              </td>
                              <td className="px-3 py-2.5 text-xs">
                                {profile.received_at ? (
                                  <div className="space-y-1">
                                    <Badge tone="success">
                                      已收货 {profile.days_since_received ?? 0} 天
                                    </Badge>
                                    {profile.deletable && (
                                      <div className="leading-5 text-amber-700">
                                        满 7 天 · 可人工清理
                                      </div>
                                    )}
                                  </div>
                                ) : (
                                  <span className="text-slate-400">未标记收货</span>
                                )}
                              </td>
                              <td className="px-3 py-2.5 text-xs leading-5 text-slate-500">
                                {profile.last_seen ? (
                                  <time dateTime={profile.last_seen} className="block tabular-nums">
                                    {formatTime(profile.last_seen)}
                                  </time>
                                ) : (
                                  '—'
                                )}
                              </td>
                              <td
                                className="whitespace-nowrap px-4 py-2.5"
                                onClick={(e) => e.stopPropagation()}
                              >
                                <div className="flex flex-col items-start gap-1.5">
                                  <Button
                                    variant="secondary"
                                    size="sm"
                                    onClick={() => setSelectedBuyerId(profile.buyer_id)}
                                  >
                                    查看记录
                                  </Button>
                                  {!profile.received_at && (
                                    <Button
                                      variant="ghost"
                                      size="sm"
                                      onClick={() => setPending({ kind: 'received', profile })}
                                    >
                                      标记已收货
                                    </Button>
                                  )}
                                  <Button
                                    variant="ghost"
                                    size="sm"
                                    className="text-rose-600 hover:bg-rose-50 hover:text-rose-700"
                                    onClick={() => setPending({ kind: 'delete', profile })}
                                  >
                                    删除档案
                                  </Button>
                                </div>
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </Card>
              </div>

              {selectedBuyerId && (
                <aside className="h-1/2 min-h-[240px] w-full shrink-0 2xl:h-full 2xl:w-[400px]">
                  <BuyerRecordPanel
                    buyerId={selectedBuyerId}
                    onClose={() => setSelectedBuyerId(null)}
                  />
                </aside>
              )}
            </div>
          )}

          {tab === 'summaries' && (
            <div className="flex h-full min-h-0 flex-col gap-3">
              <Card
                className="flex min-h-0 flex-1 flex-col"
                bodyClassName="flex min-h-0 flex-1"
                title="每日总结"
                description="按日期查看本地每日总结，或手动触发一次立即汇总。"
                actions={
                  <>
                    <input
                      aria-label="总结日期"
                      className="input input-sm w-40"
                      placeholder="YYYY-MM-DD 留空默认今天"
                      value={summarizeDay}
                      onChange={(e) => setSummarizeDay(e.target.value)}
                    />
                    <Button
                      variant="primary"
                      size="sm"
                      loading={submitting}
                      onClick={() => setPending({ kind: 'summarize' })}
                    >
                      立即生成总结
                    </Button>
                  </>
                }
              >
                <div className="flex min-h-0 flex-1 gap-3">
                  <div className="w-44 shrink-0 space-y-1 overflow-auto rounded-lg border border-slate-100 bg-slate-50/60 p-1.5">
                    {summaries.map((item) => (
                      <button
                        key={item.date}
                        type="button"
                        className={cn(
                          'w-full rounded-md px-3 py-1.5 text-left font-mono text-xs transition-colors',
                          selectedDay === item.date
                            ? 'bg-white font-medium text-slate-900 shadow-sm ring-1 ring-slate-200'
                            : 'text-slate-600 hover:bg-white',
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
                  <div className="min-w-0 flex-1 overflow-auto rounded-lg border border-slate-100 p-4">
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
                      <EmptyState
                        icon="library"
                        title="选择左侧日期查看每日总结内容"
                        description="每日总结只聚合本地互动流水，不会调用闲鱼官方数据。"
                      />
                    )}
                  </div>
                </div>
              </Card>
            </div>
          )}

          {tab === 'playbook' && (
            <Card className="min-h-0 flex-1 overflow-hidden" padded={false}>
              {loading && playbook.length === 0 ? (
                <TableSkeleton rows={6} columns={4} />
              ) : playbook.length === 0 ? (
                <EmptyState
                  icon="library"
                  title="话术库暂无条目"
                  description="生成每日总结或复用人工回复后，会逐步沉淀成可复用话术。"
                />
              ) : (
                <div className="h-full overflow-auto">
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th className="px-4 py-2.5">触发场景</th>
                        <th className="px-3 py-2.5">参考话术</th>
                        <th className="px-3 py-2.5">来源</th>
                        <th className="px-3 py-2.5">命中次数</th>
                        <th className="px-4 py-2.5">创建时间</th>
                      </tr>
                    </thead>
                    <tbody>
                      {playbook.map((entry) => (
                        <tr key={entry.entry_id} className="align-top">
                          <td className="px-4 py-2.5 font-medium text-slate-800">
                            {entry.trigger}
                          </td>
                          <td className="max-w-md px-3 py-2.5 text-slate-700">{entry.reply}</td>
                          <td className="px-3 py-2.5 text-xs text-slate-500">
                            {entry.source || '—'}
                          </td>
                          <td className="px-3 py-2.5 text-xs tabular-nums">{entry.hits}</td>
                          <td className="whitespace-nowrap px-4 py-2.5 text-xs text-slate-500">
                            {entry.created_at ? formatTime(entry.created_at) : '—'}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </Card>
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
