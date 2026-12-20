import { useCallback, useEffect, useState, type ReactNode } from 'react';
import { Link } from 'react-router-dom';
import type {
  AlertItem,
  ChannelMetricsView,
  ChannelStatus,
  DailyStatView,
  DashboardResponse,
  MonitorOverviewResponse,
  MonitorQuestionsResponse,
  PlaybookEntryView,
  ProvidersResponse,
  QqStatusResponse,
  WechatStatusResponse,
  WecomStatusResponse,
} from '../../shared/api';
import { listAlerts } from '../api/alerts';
import { toUserMessage } from '../api/errors';
import { listPlaybook } from '../api/learning';
import { getMonitorOverview } from '../api/overview';
import { getDashboard, getMonitorQuestions } from '../api/rules';
import { getLlmProviders, getQqStatus, getWechatStatus, getWecomStatus } from '../api/settings';
import { getXianyuStatus } from '../api/xianyu';
import { toast } from '../stores/toastStore';
import { cn, formatTime } from '../utils/format';
import Badge, { StatusDot, type BadgeTone } from '../components/ui/Badge';
import Button from '../components/ui/Button';
import Card from '../components/ui/Card';
import EmptyState from '../components/ui/EmptyState';
import Icon, { type IconName } from '../components/ui/Icon';
import PageHeader from '../components/ui/PageHeader';

const DAY_OPTIONS = [7, 14, 30] as const;

const TRANSPORT_LABELS: Record<string, string> = {
  websocket: 'WebSocket 长连接',
  callback: 'URL 回调',
  webhook: '仅 Webhook',
  disabled: '未启用',
};

const CHANNEL_LABELS: Record<string, string> = {
  qq: 'QQ 官方 Bot',
  wecom: '企业微信 Bot',
  wechat: '个人微信',
};

function formatPercent(ratio: number): string {
  return `${(ratio * 100).toFixed(1)}%`;
}

function deliveryRate(item: ChannelMetricsView): string {
  const total = item.notify_ok + item.notify_failed;
  if (total === 0) return '—';
  return `${((item.notify_ok / total) * 100).toFixed(0)}%`;
}

function shortDate(isoDate: string): string {
  return isoDate.length >= 10 ? isoDate.slice(5) : isoDate;
}

function TrendChart({ rows }: { rows: DailyStatView[] }) {
  const maxValue = Math.max(
    1,
    ...rows.map((r) =>
      Math.max(r.inbound_messages, r.auto_replies, r.escalations, r.customizations),
    ),
  );
  const width = Math.max(420, rows.length * 46);
  const height = 180;
  const padBottom = 26;
  const padTop = 12;
  const plotHeight = height - padTop - padBottom;
  const groupWidth = width / Math.max(rows.length, 1);
  const barWidth = Math.max(4, Math.min(10, Math.floor((groupWidth - 10) / 3)));

  return (
    <div>
      <div className="overflow-x-auto">
        <svg
          viewBox={`0 0 ${width} ${height}`}
          className="h-48 w-full min-w-[360px]"
          role="img"
          aria-label="每日消息与自动回复趋势图"
        >
          {[0, 0.5, 1].map((tick) => {
            const y = padTop + plotHeight * (1 - tick);
            return (
              <line
                key={tick}
                x1={0}
                x2={width}
                y1={y}
                y2={y}
                className="stroke-slate-200"
                strokeDasharray={tick === 0 ? undefined : '3 3'}
              />
            );
          })}
          {rows.map((row, idx) => {
            const xBase = idx * groupWidth + (groupWidth - barWidth * 3 - 4) / 2;
            const inboundH = (row.inbound_messages / maxValue) * plotHeight;
            const replyH = (row.auto_replies / maxValue) * plotHeight;
            const escH = (row.escalations / maxValue) * plotHeight;
            return (
              <g key={row.date}>
                <rect
                  x={xBase}
                  y={padTop + plotHeight - inboundH}
                  width={barWidth}
                  height={Math.max(inboundH, row.inbound_messages > 0 ? 2 : 0)}
                  rx={1.5}
                  className="fill-slate-300"
                >
                  <title>{`${row.date} 入站：${row.inbound_messages}`}</title>
                </rect>
                <rect
                  x={xBase + barWidth + 2}
                  y={padTop + plotHeight - replyH}
                  width={barWidth}
                  height={Math.max(replyH, row.auto_replies > 0 ? 2 : 0)}
                  rx={1.5}
                  className="fill-emerald-500"
                >
                  <title>{`${row.date} 自动回复：${row.auto_replies}（定制 ${row.customizations}）`}</title>
                </rect>
                <rect
                  x={xBase + (barWidth + 2) * 2}
                  y={padTop + plotHeight - escH}
                  width={barWidth}
                  height={Math.max(escH, row.escalations > 0 ? 2 : 0)}
                  rx={1.5}
                  className="fill-amber-500"
                >
                  <title>{`${row.date} 转人工：${row.escalations}`}</title>
                </rect>
                <text
                  x={idx * groupWidth + groupWidth / 2}
                  y={height - 8}
                  textAnchor="middle"
                  className="fill-slate-500 text-[10px]"
                >
                  {shortDate(row.date)}
                </text>
              </g>
            );
          })}
        </svg>
      </div>
      <div className="mt-3 flex flex-wrap gap-4 text-xs text-slate-500">
        <span className="flex items-center gap-1.5">
          <span className="inline-block h-2.5 w-2.5 rounded-sm bg-slate-300" />
          入站消息
        </span>
        <span className="flex items-center gap-1.5">
          <span className="inline-block h-2.5 w-2.5 rounded-sm bg-emerald-500" />
          自动回复
        </span>
        <span className="flex items-center gap-1.5">
          <span className="inline-block h-2.5 w-2.5 rounded-sm bg-amber-500" />
          捞人转人工
        </span>
      </div>
    </div>
  );
}

const CHANNEL_TONE: Record<string, BadgeTone> = {
  qq: 'info',
  wecom: 'success',
  wechat: 'brand',
};

function KpiCard({
  label,
  value,
  hint,
  icon,
  to,
  accent,
  children,
}: {
  label: string;
  value: string | number;
  hint?: string;
  icon: IconName;
  to?: string;
  accent?: 'amber' | 'emerald';
  children?: ReactNode;
}) {
  const body = (
    <>
      <div className="flex items-start justify-between gap-2">
        <div className="text-xs font-medium text-slate-500">{label}</div>
        <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-slate-50 text-slate-400">
          <Icon name={icon} size={15} />
        </span>
      </div>
      <div
        className={cn(
          'mt-2 text-2xl font-semibold tabular-nums tracking-tight',
          accent === 'amber'
            ? 'text-amber-700'
            : accent === 'emerald'
              ? 'text-emerald-700'
              : 'text-slate-900',
        )}
      >
        {value}
      </div>
      {hint && <div className="mt-1 text-[11px] text-slate-400">{hint}</div>}
      {children && (
        <div className="mt-2.5 flex flex-wrap gap-x-3 gap-y-1 text-xs text-slate-500">
          {children}
        </div>
      )}
    </>
  );

  if (to) {
    return (
      <Link
        to={to}
        className="card block p-4 transition duration-150 hover:-translate-y-0.5 hover:border-slate-300 hover:shadow-lift"
      >
        {body}
      </Link>
    );
  }
  return <div className="card p-4">{body}</div>;
}

function ChannelCard({
  to,
  title,
  icon,
  tone,
  status,
  children,
}: {
  to: string;
  title: string;
  icon: IconName;
  tone: 'success' | 'warning' | 'neutral' | 'danger' | 'info';
  status: string;
  children: ReactNode;
}) {
  return (
    <Link
      to={to}
      className="card group block p-4 transition duration-150 hover:-translate-y-0.5 hover:border-slate-300 hover:shadow-lift"
    >
      <div className="flex items-center justify-between gap-2">
        <span className="flex items-center gap-2 text-xs font-medium text-slate-700">
          <Icon name={icon} size={15} className="text-slate-400" />
          {title}
        </span>
        <span
          className={cn(
            'chip',
            tone === 'success' && 'chip-success',
            tone === 'warning' && 'chip-warning',
            tone === 'danger' && 'chip-danger',
            tone === 'info' && 'chip-info',
            tone === 'neutral' && 'chip-neutral',
          )}
        >
          <StatusDot tone={tone} />
          {status}
        </span>
      </div>
      <div className="mt-2 space-y-1 text-xs text-slate-500">{children}</div>
    </Link>
  );
}

export default function OverviewPage() {
  const [days, setDays] = useState<number>(7);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [overview, setOverview] = useState<MonitorOverviewResponse | null>(null);
  const [xianyu, setXianyu] = useState<ChannelStatus | null>(null);
  const [providers, setProviders] = useState<ProvidersResponse | null>(null);
  const [qqStatus, setQqStatus] = useState<QqStatusResponse | null>(null);
  const [wecomStatus, setWecomStatus] = useState<WecomStatusResponse | null>(null);
  const [wechatStatus, setWechatStatus] = useState<WechatStatusResponse | null>(null);
  const [questions, setQuestions] = useState<MonitorQuestionsResponse | null>(null);
  const [playbook, setPlaybook] = useState<PlaybookEntryView[]>([]);
  const [alerts, setAlerts] = useState<AlertItem[]>([]);
  const [dashboard, setDashboard] = useState<DashboardResponse | null>(null);
  const [loadingDashboard, setLoadingDashboard] = useState(false);

  const loadAll = useCallback(async (targetDays: number, signal?: AbortSignal) => {
    setLoading(true);
    setError(null);
    try {
      const ov = await getMonitorOverview(targetDays, signal);
      if (signal?.aborted) return;
      setOverview(ov);

      const [xyRes, llmRes, qqRes, wcRes, wxRes, qRes, pbRes, alRes] = await Promise.allSettled([
        getXianyuStatus(signal),
        getLlmProviders(signal),
        getQqStatus(signal),
        getWecomStatus(signal),
        getWechatStatus(signal),
        getMonitorQuestions({ days: targetDays, limit: 8 }, signal),
        listPlaybook(signal),
        listAlerts({ limit: 5 }, signal),
      ]);
      if (signal?.aborted) return;
      if (xyRes.status === 'fulfilled') setXianyu(xyRes.value);
      if (llmRes.status === 'fulfilled') setProviders(llmRes.value);
      if (qqRes.status === 'fulfilled') setQqStatus(qqRes.value);
      if (wcRes.status === 'fulfilled') setWecomStatus(wcRes.value);
      if (wxRes.status === 'fulfilled') setWechatStatus(wxRes.value);
      if (qRes.status === 'fulfilled') setQuestions(qRes.value);
      if (pbRes.status === 'fulfilled') {
        const sorted = [...pbRes.value.entries].sort((a, b) => b.hits - a.hits).slice(0, 5);
        setPlaybook(sorted);
      }
      if (alRes.status === 'fulfilled') setAlerts(alRes.value.alerts);
    } catch (err) {
      if (signal?.aborted) return;
      setError(toUserMessage(err));
    } finally {
      if (!signal?.aborted) setLoading(false);
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void loadAll(days, controller.signal);
    return () => controller.abort();
  }, [days, loadAll]);

  const handleLoadDashboard = async (): Promise<void> => {
    setLoadingDashboard(true);
    try {
      const res = await getDashboard();
      setDashboard(res);
      if (!res.ok) toast.info(res.note || res.error || '未能读取看板抓取值');
    } catch (err) {
      toast.error(toUserMessage(err));
    } finally {
      setLoadingDashboard(false);
    }
  };

  const activeProvider = providers?.providers.find((item) => item.active) ?? null;
  const maxReasonCount = Math.max(
    1,
    ...(overview?.escalation_reasons.map((item) => item.count) ?? [1]),
  );

  return (
    <div className="page-shell">
      <PageHeader
        eyebrow="运营总览"
        title="运营总览看板"
        description={
          overview?.data_note ??
          '统计数据来自本地审计日志、会话记录与学习档案，不含闲鱼官方交易/物流数据。'
        }
        actions={
          <>
            <div className="flex items-center gap-0.5 rounded-lg border border-slate-200 bg-white p-0.5">
              {DAY_OPTIONS.map((option) => (
                <button
                  key={option}
                  type="button"
                  className={cn(
                    'rounded-md px-2.5 py-1 text-xs transition-colors',
                    days === option
                      ? 'bg-slate-900 font-medium text-white'
                      : 'text-slate-600 hover:bg-slate-100',
                  )}
                  aria-pressed={days === option}
                  onClick={() => setDays(option)}
                >
                  近 {option} 天
                </button>
              ))}
            </div>
            <Button
              variant="secondary"
              loading={loading}
              icon={<Icon name="refresh" size={15} />}
              onClick={() => void loadAll(days)}
            >
              {loading ? '刷新中…' : '刷新数据'}
            </Button>
          </>
        }
      />

      {error && (
        <div
          role="alert"
          className="mb-4 flex items-start gap-2 rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700"
        >
          <Icon name="alert" size={16} className="mt-0.5" />
          <span>{error}</span>
        </div>
      )}

      {/* 核心 KPI */}
      <section
        className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-5"
        aria-label="核心指标"
      >
        <KpiCard
          label="会话总量"
          value={overview?.sessions.total ?? 0}
          hint="本地会话状态机"
          icon="chat"
          to="/sessions"
        >
          <span className="text-emerald-700">自动 {overview?.sessions.auto ?? 0}</span>
          <span className="text-amber-700">暂停 {overview?.sessions.paused ?? 0}</span>
          <span>关闭 {overview?.sessions.closed ?? 0}</span>
        </KpiCard>

        <KpiCard
          label={`近 ${days} 天自动回复`}
          value={overview?.window_totals.auto_replies ?? 0}
          hint={`今日 ${overview?.today.auto_replies ?? 0} 条`}
          icon="spark"
          accent="emerald"
        >
          <span className="font-medium text-emerald-700">
            托管率 {formatPercent(overview?.auto_reply_rate ?? 0)}
          </span>
          <span>限频跳过 {overview?.window_totals.rate_limited ?? 0} 次</span>
        </KpiCard>

        <KpiCard
          label="捞人 / 定制 / 告警"
          value={overview?.window_totals.escalations ?? 0}
          hint="近窗口内转人工次数"
          icon="bell"
          to="/alerts"
          accent="amber"
        >
          <span>定制 {overview?.window_totals.customizations ?? 0}</span>
          <span>异常告警 {overview?.window_totals.alerts ?? 0}</span>
        </KpiCard>

        <KpiCard
          label="客户档案与话术库"
          value={overview?.customers.total_profiles ?? 0}
          hint="只存在本地的学习数据"
          icon="users"
          to="/learning"
        >
          <span>定制线索 {overview?.customers.with_customization ?? 0}</span>
          <span>话术命中 {overview?.customers.total_playbook_hits ?? 0} 次</span>
        </KpiCard>

        <KpiCard
          label={`近 ${days} 天入站消息`}
          value={overview?.window_totals.inbound_messages ?? 0}
          hint={`今日 ${overview?.today.inbound_messages ?? 0} 条`}
          icon="activity"
        >
          <span>汇总周期 {days} 天</span>
          <span>仅本地记录</span>
        </KpiCard>
      </section>

      {/* 全通道健康状态 */}
      <section className="mt-5" aria-label="全通道健康状态">
        <div className="mb-2.5 flex items-center justify-between">
          <h2 className="section-title">全通道健康状态</h2>
          <Link to="/settings" className="text-xs text-slate-500 hover:text-slate-900">
            通道配置 →
          </Link>
        </div>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-5">
          <ChannelCard
            to="/login"
            title="闲鱼通道"
            icon="key"
            tone={xianyu?.connected ? 'success' : 'neutral'}
            status={xianyu?.connected ? '已连接' : (xianyu?.backend ?? '未知')}
          >
            <p className="truncate">
              Cookie：{xianyu?.cookie_configured ? (xianyu.unb_masked ?? '已配置') : '未配置'}
            </p>
            <p className="text-slate-400">
              预计过期：{xianyu?.expires_at ? formatTime(xianyu.expires_at) : '未记录'}
            </p>
          </ChannelCard>

          <ChannelCard
            to="/settings"
            title="LLM 供应商"
            icon="spark"
            tone={activeProvider?.last_error ? 'warning' : 'info'}
            status={providers?.active ?? '未配置'}
          >
            <p>
              失败次数：{activeProvider?.failures ?? 0} · 共 {providers?.providers.length ?? 0} 家
            </p>
            <p className="truncate text-rose-600">{activeProvider?.last_error ?? '运行正常'}</p>
          </ChannelCard>

          <ChannelCard
            to="/settings"
            title="QQ 官方 Bot"
            icon="chat"
            tone={qqStatus?.ws_connected ? 'success' : qqStatus?.configured ? 'info' : 'neutral'}
            status={
              qqStatus?.ws_connected ? 'WS 已连接' : qqStatus?.configured ? '已配置' : '未配置'
            }
          >
            <p>
              白名单 {qqStatus?.admin_count ?? 0} 人 · 指令
              {qqStatus?.commands_ready ? '就绪' : '未就绪'}
            </p>
            <p className="truncate text-rose-600">{qqStatus?.last_ws_error ?? '运行正常'}</p>
          </ChannelCard>

          <ChannelCard
            to="/settings"
            title="企业微信 Bot"
            icon="chat"
            tone={
              wecomStatus?.ws_connected || wecomStatus?.callback_configured ? 'success' : 'neutral'
            }
            status={TRANSPORT_LABELS[wecomStatus?.transport ?? 'disabled'] ?? '未启用'}
          >
            <p>
              白名单 {wecomStatus?.admin_count ?? 0} 人 · 指令
              {wecomStatus?.commands_ready ? '就绪' : '未就绪'}
            </p>
            <p className="truncate text-rose-600">{wecomStatus?.last_ws_error ?? '运行正常'}</p>
          </ChannelCard>

          <ChannelCard
            to="/settings"
            title="个人微信"
            icon="chat"
            tone={wechatStatus?.ready ? 'success' : wechatStatus?.logged_in ? 'warning' : 'neutral'}
            status={
              wechatStatus?.ready
                ? '已就绪'
                : wechatStatus?.logged_in
                  ? '已登录'
                  : wechatStatus?.configured
                    ? '已配置'
                    : '未配置'
            }
          >
            <p>
              发送白名单 {wechatStatus?.notify_target_count ?? 0} 个 · 指令管理员{' '}
              {wechatStatus?.admin_count ?? 0} 人
            </p>
            <p className="truncate text-rose-600">{wechatStatus?.last_error ?? '运行正常'}</p>
          </ChannelCard>
        </div>
      </section>

      {/* 趋势图 + 转人工原因 */}
      <section className="mt-5 grid grid-cols-1 gap-4 lg:grid-cols-3">
        <Card
          className="lg:col-span-2"
          title="每日消息与回复趋势"
          description={`近 ${days} 天；悬停柱形可查看当日明细`}
        >
          {overview && overview.daily.length > 0 ? (
            <TrendChart rows={overview.daily} />
          ) : (
            <EmptyState
              icon="activity"
              title="暂无趋势数据"
              description="产生真实的会话与回复后，这里会按天汇总入站、自动回复与转人工次数。"
            />
          )}
        </Card>

        <Card title="护栏与转人工原因分布" description="命中护栏或需要人工介入的具体原因">
          {overview && overview.escalation_reasons.length > 0 ? (
            <div className="space-y-3">
              {overview.escalation_reasons.map((item) => (
                <div key={item.reason} className="space-y-1">
                  <div className="flex items-center justify-between gap-2 text-xs">
                    <span className="truncate text-slate-700">{item.reason}</span>
                    <span className="font-medium tabular-nums text-slate-900">{item.count}</span>
                  </div>
                  <div className="h-1.5 w-full overflow-hidden rounded-full bg-slate-100">
                    <svg
                      viewBox="0 0 100 6"
                      preserveAspectRatio="none"
                      className="block h-full w-full"
                      aria-hidden="true"
                    >
                      <rect
                        x={0}
                        y={0}
                        width={Math.max(6, (item.count / maxReasonCount) * 100)}
                        height={6}
                        rx={3}
                        className="fill-amber-500"
                      />
                    </svg>
                  </div>
                </div>
              ))}
            </div>
          ) : (
            <EmptyState
              icon="shield"
              title={`近 ${days} 天暂无转人工记录`}
              description="护栏拦截与人工接管会记录在这里。"
            />
          )}
        </Card>
      </section>

      {/* 通道效率 + 高频问题缺口 */}
      <section className="mt-4 grid grid-cols-1 gap-4 lg:grid-cols-2">
        <Card
          padded={false}
          title="QQ / 企业微信 / 个人微信通道统计"
          description="共享会话锁按买家接管渠道拦截跨渠道写入；“冲突拦截”为窗口内被阻止的跨渠道操作。"
        >
          <div className="overflow-x-auto">
            <table className="data-table">
              <thead>
                <tr>
                  <th className="px-5 py-2">通道</th>
                  <th className="px-3 py-2">通知成功/失败</th>
                  <th className="px-3 py-2">送达率</th>
                  <th className="px-3 py-2">指令</th>
                  <th className="px-3 py-2">冲突拦截</th>
                  <th className="px-3 py-2">NL 确认</th>
                  <th className="px-5 py-2">群答疑</th>
                </tr>
              </thead>
              <tbody>
                {(overview?.channels ?? []).map((ch) => (
                  <tr key={ch.channel}>
                    <td className="px-5 py-2.5">
                      <Badge tone={CHANNEL_TONE[ch.channel] ?? 'neutral'}>
                        {CHANNEL_LABELS[ch.channel] ?? ch.channel}
                      </Badge>
                    </td>
                    <td className="px-3 py-2.5 text-slate-600">
                      {ch.notify_ok} / {ch.notify_failed}
                    </td>
                    <td className="px-3 py-2.5 tabular-nums text-slate-600">{deliveryRate(ch)}</td>
                    <td className="px-3 py-2.5 text-slate-600">{ch.commands}</td>
                    <td className="px-3 py-2.5 text-slate-600">{ch.conflicts}</td>
                    <td className="px-3 py-2.5 text-slate-600">{ch.nl_confirmed}</td>
                    <td className="px-5 py-2.5 text-slate-600">{ch.chat_answers}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>

        <Card
          title="高频问题与规则缺口"
          description="来自本地会话问题聚合，可据此补规则或商品资料。"
          actions={
            <Link to="/rules" className="text-xs text-slate-500 hover:text-slate-900">
              去补齐 →
            </Link>
          }
        >
          {questions && questions.gaps.length > 0 && (
            <div className="mb-3 flex flex-wrap gap-1.5">
              {questions.gaps.map((gap) => (
                <Badge key={gap.topic} tone="danger">
                  缺口：{gap.topic}（{gap.question_count}）
                </Badge>
              ))}
            </div>
          )}
          {questions && questions.questions.length > 0 ? (
            <ul className="space-y-1.5 text-xs">
              {questions.questions.slice(0, 5).map((q) => (
                <li
                  key={q.question}
                  className="flex items-center justify-between gap-2 rounded-md bg-slate-50 px-2.5 py-1.5"
                >
                  <span className="truncate text-slate-700">{q.question}</span>
                  <span className="shrink-0 tabular-nums text-slate-500">
                    {q.count} 次 / {q.buyer_count} 人
                  </span>
                </li>
              ))}
            </ul>
          ) : (
            <EmptyState
              icon="chat"
              title="暂无高频提问数据"
              description="会话中反复出现的问题会自动聚合到这里。"
            />
          )}
        </Card>
      </section>

      {/* 热门商品 + 话术 TOP5 + 最新告警 */}
      <section className="mt-4 grid grid-cols-1 gap-4 lg:grid-cols-3">
        <Card
          title="热门咨询商品"
          description="按咨询买家数排序"
          actions={
            <Link to="/rules" className="text-xs text-slate-500 hover:text-slate-900">
              管理资料 →
            </Link>
          }
        >
          {overview && overview.hot_items.length > 0 ? (
            <ul className="space-y-2 text-xs">
              {overview.hot_items.map((item) => (
                <li
                  key={item.item_id}
                  className="flex items-center justify-between gap-2 rounded-lg border border-slate-100 px-2.5 py-2"
                >
                  <div className="min-w-0 pr-2">
                    <div className="truncate font-medium text-slate-800">{item.title}</div>
                    <div className="mt-0.5 text-[11px] text-slate-500">
                      {item.has_notes ? '已填文字' : '缺补充文字'} · 图片 {item.image_count} 张
                    </div>
                  </div>
                  <span className="chip-neutral shrink-0">{item.buyer_count} 人</span>
                </li>
              ))}
            </ul>
          ) : (
            <EmptyState
              icon="tag"
              title="暂无商品咨询记录"
              description="买家提到商品后，这里会汇总咨询热度与资料完整度。"
            />
          )}
        </Card>

        <Card
          title="话术复用 TOP 5"
          description="从人工回复中沉淀的高频话术"
          actions={
            <Link to="/learning" className="text-xs text-slate-500 hover:text-slate-900">
              查看全部 →
            </Link>
          }
        >
          {playbook.length > 0 ? (
            <ul className="space-y-2 text-xs">
              {playbook.map((entry) => (
                <li key={entry.entry_id} className="rounded-lg border border-slate-100 px-2.5 py-2">
                  <div className="flex items-center justify-between gap-2">
                    <span className="truncate font-medium text-slate-800">{entry.trigger}</span>
                    <span className="shrink-0 tabular-nums text-emerald-700">
                      命中 {entry.hits}
                    </span>
                  </div>
                  <p className="mt-0.5 truncate text-slate-500">{entry.reply}</p>
                </li>
              ))}
            </ul>
          ) : (
            <EmptyState
              icon="library"
              title="暂无沉淀话术"
              description="标记收货或生成每日总结后，会逐步沉淀可复用话术。"
            />
          )}
        </Card>

        <Card
          title="最新告警与捞人"
          description="近 5 条审计派生事件"
          actions={
            <Link to="/alerts" className="text-xs text-slate-500 hover:text-slate-900">
              全部告警 →
            </Link>
          }
        >
          {alerts.length > 0 ? (
            <ul className="space-y-2 text-xs">
              {alerts.map((item, idx) => (
                <li
                  key={`${item.ts}-${item.event}-${idx}`}
                  className="rounded-lg border border-slate-100 px-2.5 py-2"
                >
                  <div className="flex items-center justify-between gap-2">
                    <Badge tone={item.kind === 'alert' ? 'danger' : 'warning'}>{item.kind}</Badge>
                    <span className="text-[11px] text-slate-400">{formatTime(item.ts)}</span>
                  </div>
                  <p className="mt-1 truncate text-slate-600">{item.summary}</p>
                </li>
              ))}
            </ul>
          ) : (
            <EmptyState
              icon="bell"
              title="暂无告警记录"
              description="发生捞人、定制转发或异常时会出现在这里。"
            />
          )}
        </Card>
      </section>

      {/* P3 鱼小铺抓取值 */}
      <section className="mt-4">
        <Card
          title="鱼小铺看板（页面抓取值 · 非官方 API）"
          description="实验性只读抓取（P3），点击按钮后独立子进程抓取一次，不影响自动回复主链路。"
          actions={
            <Button
              variant="secondary"
              loading={loadingDashboard}
              onClick={() => void handleLoadDashboard()}
            >
              {loadingDashboard ? '抓取中…' : '读取抓取值'}
            </Button>
          }
        >
          {dashboard ? (
            <div className="rounded-lg bg-slate-50 p-3 text-xs">
              <p className="text-slate-600">
                {dashboard.note}
                {dashboard.fetched_at ? `（抓取时间：${formatTime(dashboard.fetched_at)}）` : ''}
              </p>
              {dashboard.ok && dashboard.metrics.length > 0 ? (
                <div className="mt-2 grid grid-cols-2 gap-2 sm:grid-cols-4">
                  {dashboard.metrics.map((m) => (
                    <div key={m.label} className="rounded-lg border border-slate-200 bg-white p-2">
                      <div className="text-slate-500">{m.label}（抓取值）</div>
                      <div className="mt-0.5 text-sm font-semibold tabular-nums text-slate-900">
                        {m.value}
                      </div>
                    </div>
                  ))}
                </div>
              ) : dashboard.error ? (
                <p className="mt-2 text-rose-600">{dashboard.error}</p>
              ) : null}
            </div>
          ) : (
            <p className="text-xs text-slate-500">
              需要时再读取：抓取会在独立子进程执行，不阻塞会话与自动回复。
            </p>
          )}
        </Card>
      </section>
    </div>
  );
}
