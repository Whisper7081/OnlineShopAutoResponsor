import { useCallback, useEffect, useState } from 'react';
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
import {
  getLlmProviders,
  getQqStatus,
  getWechatStatus,
  getWecomStatus,
} from '../api/settings';
import { getXianyuStatus } from '../api/xianyu';
import { toast } from '../stores/toastStore';
import { cn, formatTime } from '../utils/format';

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
    ...rows.map((r) => Math.max(r.inbound_messages, r.auto_replies, r.escalations, r.customizations)),
  );
  const width = Math.max(420, rows.length * 46);
  const height = 180;
  const padBottom = 26;
  const padTop = 12;
  const plotHeight = height - padTop - padBottom;
  const groupWidth = width / Math.max(rows.length, 1);
  const barWidth = Math.max(4, Math.min(10, Math.floor((groupWidth - 10) / 3)));

  return (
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
                className="fill-slate-400"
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
      <div className="mt-2 flex flex-wrap gap-4 text-xs text-slate-500">
        <span className="flex items-center gap-1.5">
          <span className="inline-block h-2.5 w-2.5 rounded-sm bg-slate-400" />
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

      const [xyRes, llmRes, qqRes, wcRes, wxRes, qRes, pbRes, alRes] =
        await Promise.allSettled([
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
    <div className="mx-auto max-w-6xl space-y-5">
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-lg font-semibold text-slate-900">运营总览看板</h1>
          <p className="mt-0.5 text-xs text-slate-500">
            {overview?.data_note ??
              '统计数据来自本地审计日志、会话记录与学习档案，不含闲鱼官方交易/物流数据。'}
          </p>
        </div>
        <div className="flex items-center gap-2">
          <div className="flex rounded-md border border-slate-200 bg-white p-0.5">
            {DAY_OPTIONS.map((option) => (
              <button
                key={option}
                type="button"
                className={cn(
                  'rounded px-2.5 py-1 text-xs',
                  days === option
                    ? 'bg-slate-900 font-medium text-white'
                    : 'text-slate-600 hover:bg-slate-100',
                )}
                onClick={() => setDays(option)}
              >
                近 {option} 天
              </button>
            ))}
          </div>
          <button
            type="button"
            className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs text-slate-700 hover:bg-slate-50 disabled:opacity-50"
            disabled={loading}
            onClick={() => void loadAll(days)}
          >
            {loading ? '刷新中…' : '刷新数据'}
          </button>
        </div>
      </header>

      {error && (
        <div className="rounded-md border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700">
          {error}
        </div>
      )}

      {/* 核心 KPI */}
      <section className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-5">
        <Link
          to="/sessions"
          className="rounded-lg border border-slate-200 bg-white p-4 transition hover:border-slate-400"
        >
          <div className="text-xs text-slate-500">会话总量</div>
          <div className="mt-1 text-2xl font-semibold text-slate-900">
            {overview?.sessions.total ?? 0}
          </div>
          <div className="mt-2 flex gap-2 text-xs text-slate-500">
            <span className="text-emerald-700">自动 {overview?.sessions.auto ?? 0}</span>
            <span className="text-amber-700">暂停 {overview?.sessions.paused ?? 0}</span>
            <span>关闭 {overview?.sessions.closed ?? 0}</span>
          </div>
        </Link>

        <div className="rounded-lg border border-slate-200 bg-white p-4">
          <div className="text-xs text-slate-500">近 {days} 天自动回复</div>
          <div className="mt-1 flex items-baseline gap-2">
            <span className="text-2xl font-semibold text-slate-900">
              {overview?.window_totals.auto_replies ?? 0}
            </span>
            <span className="text-xs font-medium text-emerald-700">
              托管率 {formatPercent(overview?.auto_reply_rate ?? 0)}
            </span>
          </div>
          <div className="mt-2 text-xs text-slate-500">
            今日 {overview?.today.auto_replies ?? 0} 条 · 限频跳过{' '}
            {overview?.window_totals.rate_limited ?? 0} 次
          </div>
        </div>

        <Link
          to="/alerts"
          className="rounded-lg border border-slate-200 bg-white p-4 transition hover:border-slate-400"
        >
          <div className="text-xs text-slate-500">捞人 / 定制 / 告警</div>
          <div className="mt-1 flex items-baseline gap-2">
            <span className="text-2xl font-semibold text-amber-700">
              {overview?.window_totals.escalations ?? 0}
            </span>
            <span className="text-xs text-slate-500">次捞人</span>
          </div>
          <div className="mt-2 text-xs text-slate-500">
            定制 {overview?.window_totals.customizations ?? 0} · 异常告警{' '}
            {overview?.window_totals.alerts ?? 0}
          </div>
        </Link>

        <Link
          to="/learning"
          className="rounded-lg border border-slate-200 bg-white p-4 transition hover:border-slate-400"
        >
          <div className="text-xs text-slate-500">客户档案与话术库</div>
          <div className="mt-1 text-2xl font-semibold text-slate-900">
            {overview?.customers.total_profiles ?? 0}
          </div>
          <div className="mt-2 text-xs text-slate-500">
            定制线索 {overview?.customers.with_customization ?? 0} · 话术命中{' '}
            {overview?.customers.total_playbook_hits ?? 0} 次
          </div>
        </Link>
      </section>

      {/* 全通道健康状态 */}
      <section className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <Link
          to="/login"
          className="rounded-lg border border-slate-200 bg-white p-3.5 text-xs hover:border-slate-400"
        >
          <div className="flex items-center justify-between">
            <span className="font-medium text-slate-700">闲鱼通道</span>
            <span
              className={cn(
                'rounded px-1.5 py-0.5',
                xianyu?.connected
                  ? 'bg-emerald-50 text-emerald-700'
                  : 'bg-slate-100 text-slate-600',
              )}
            >
              {xianyu?.connected ? '已连接' : xianyu?.backend ?? '未知'}
            </span>
          </div>
          <p className="mt-1.5 text-slate-500">
            Cookie：{xianyu?.cookie_configured ? xianyu.unb_masked ?? '已配置' : '未配置'}
          </p>
          {xianyu?.expires_at && (
            <p className="mt-0.5 text-slate-400">预计过期：{formatTime(xianyu.expires_at)}</p>
          )}
        </Link>

        <Link
          to="/settings"
          className="rounded-lg border border-slate-200 bg-white p-3.5 text-xs hover:border-slate-400"
        >
          <div className="flex items-center justify-between">
            <span className="font-medium text-slate-700">LLM 供应商</span>
            <span className="rounded bg-slate-100 px-1.5 py-0.5 text-slate-700">
              {providers?.active ?? '—'}
            </span>
          </div>
          <p className="mt-1.5 text-slate-500">
            失败次数：{activeProvider?.failures ?? 0} · 共 {providers?.providers.length ?? 0} 家
          </p>
          {activeProvider?.last_error && (
            <p className="mt-0.5 truncate text-rose-600">{activeProvider.last_error}</p>
          )}
        </Link>

        <Link
          to="/settings"
          className="rounded-lg border border-slate-200 bg-white p-3.5 text-xs hover:border-slate-400"
        >
          <div className="flex items-center justify-between">
            <span className="font-medium text-slate-700">QQ 官方 Bot</span>
            <span
              className={cn(
                'rounded px-1.5 py-0.5',
                qqStatus?.ws_connected
                  ? 'bg-emerald-50 text-emerald-700'
                  : 'bg-slate-100 text-slate-600',
              )}
            >
              {qqStatus?.ws_connected ? 'WS 已连接' : qqStatus?.configured ? '已配置' : '未配置'}
            </span>
          </div>
          <p className="mt-1.5 text-slate-500">
            白名单 {qqStatus?.admin_count ?? 0} 人 · 指令{' '}
            {qqStatus?.commands_ready ? '就绪' : '未就绪'}
          </p>
          {qqStatus?.last_ws_error && (
            <p className="mt-0.5 truncate text-rose-600">{qqStatus.last_ws_error}</p>
          )}
        </Link>

        <Link
          to="/settings"
          className="rounded-lg border border-slate-200 bg-white p-3.5 text-xs hover:border-slate-400"
        >
          <div className="flex items-center justify-between">
            <span className="font-medium text-slate-700">企业微信 Bot</span>
            <span
              className={cn(
                'rounded px-1.5 py-0.5',
                wecomStatus?.ws_connected || wecomStatus?.callback_configured
                  ? 'bg-emerald-50 text-emerald-700'
                  : 'bg-slate-100 text-slate-600',
              )}
            >
              {TRANSPORT_LABELS[wecomStatus?.transport ?? 'disabled'] ?? '未启用'}
            </span>
          </div>
          <p className="mt-1.5 text-slate-500">
            白名单 {wecomStatus?.admin_count ?? 0} 人 · 指令{' '}
            {wecomStatus?.commands_ready ? '就绪' : '未就绪'}
          </p>
          {wecomStatus?.last_ws_error && (
            <p className="mt-0.5 truncate text-rose-600">{wecomStatus.last_ws_error}</p>
          )}
        </Link>

        <Link
          to="/settings"
          className="rounded-lg border border-slate-200 bg-white p-3.5 text-xs hover:border-slate-400"
        >
          <div className="flex items-center justify-between">
            <span className="font-medium text-slate-700">个人微信</span>
            <span
              className={cn(
                'rounded px-1.5 py-0.5',
                wechatStatus?.ready
                  ? 'bg-emerald-50 text-emerald-700'
                  : 'bg-slate-100 text-slate-600',
              )}
            >
              {wechatStatus?.ready
                ? '已就绪'
                : wechatStatus?.logged_in
                  ? '已登录'
                  : wechatStatus?.configured
                    ? '已配置'
                    : '未配置'}
            </span>
          </div>
          <p className="mt-1.5 text-slate-500">
            发送白名单 {wechatStatus?.notify_target_count ?? 0} 个 · 指令管理员{' '}
            {wechatStatus?.admin_count ?? 0} 人
          </p>
          {wechatStatus?.last_error && (
            <p className="mt-0.5 truncate text-rose-600">{wechatStatus.last_error}</p>
          )}
        </Link>
      </section>

      {/* 趋势图 + 转人工原因 */}
      <section className="grid grid-cols-1 gap-4 lg:grid-cols-3">
        <div className="rounded-lg border border-slate-200 bg-white p-4 lg:col-span-2">
          <h2 className="mb-3 text-sm font-semibold text-slate-800">每日消息与回复趋势</h2>
          {overview && overview.daily.length > 0 ? (
            <TrendChart rows={overview.daily} />
          ) : (
            <p className="py-10 text-center text-xs text-slate-400">暂无趋势数据</p>
          )}
        </div>

        <div className="rounded-lg border border-slate-200 bg-white p-4">
          <h2 className="mb-3 text-sm font-semibold text-slate-800">护栏与转人工原因分布</h2>
          {overview && overview.escalation_reasons.length > 0 ? (
            <div className="space-y-2.5">
              {overview.escalation_reasons.map((item) => (
                <div key={item.reason} className="space-y-1">
                  <div className="flex items-center justify-between text-xs">
                    <span className="truncate text-slate-700">{item.reason}</span>
                    <span className="font-medium text-slate-900">{item.count}</span>
                  </div>
                  <div className="h-1.5 w-full overflow-hidden rounded bg-slate-100">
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
            <p className="py-10 text-center text-xs text-slate-400">近 {days} 天暂无转人工记录</p>
          )}
        </div>
      </section>

      {/* 双通道效率 + 高频问题缺口 */}
      <section className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <div className="rounded-lg border border-slate-200 bg-white p-4">
          <h2 className="mb-1 text-sm font-semibold text-slate-800">
            QQ / 企业微信 / 个人微信通道统计
          </h2>
          <p className="mb-3 text-[11px] text-slate-400">
            共享会话锁按买家接管渠道拦截跨渠道写入；“冲突拦截”为窗口内被阻止的跨渠道操作。
          </p>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="border-b border-slate-200 text-slate-500">
                  <th className="pb-2 font-medium">通道</th>
                  <th className="pb-2 font-medium">通知成功/失败</th>
                  <th className="pb-2 font-medium">送达率</th>
                  <th className="pb-2 font-medium">指令</th>
                  <th className="pb-2 font-medium">冲突拦截</th>
                  <th className="pb-2 font-medium">NL 确认</th>
                  <th className="pb-2 font-medium">群答疑</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {(overview?.channels ?? []).map((ch) => (
                  <tr key={ch.channel}>
                    <td className="py-2 font-medium text-slate-800">
                      {CHANNEL_LABELS[ch.channel] ?? ch.channel}
                    </td>
                    <td className="py-2 text-slate-600">
                      {ch.notify_ok} / {ch.notify_failed}
                    </td>
                    <td className="py-2 text-slate-600">{deliveryRate(ch)}</td>
                    <td className="py-2 text-slate-600">{ch.commands}</td>
                    <td className="py-2 text-slate-600">{ch.conflicts}</td>
                    <td className="py-2 text-slate-600">{ch.nl_confirmed}</td>
                    <td className="py-2 text-slate-600">{ch.chat_answers}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>

        <div className="rounded-lg border border-slate-200 bg-white p-4">
          <div className="mb-3 flex items-center justify-between">
            <h2 className="text-sm font-semibold text-slate-800">高频问题与规则缺口</h2>
            <Link to="/rules" className="text-xs text-slate-600 hover:text-slate-900">
              去补齐 →
            </Link>
          </div>
          {questions && questions.gaps.length > 0 ? (
            <div className="mb-3 flex flex-wrap gap-1.5">
              {questions.gaps.map((gap) => (
                <span
                  key={gap.topic}
                  className="rounded border border-rose-200 bg-rose-50 px-2 py-0.5 text-xs text-rose-700"
                >
                  缺口：{gap.topic}（{gap.question_count}）
                </span>
              ))}
            </div>
          ) : null}
          {questions && questions.questions.length > 0 ? (
            <ul className="space-y-1.5 text-xs">
              {questions.questions.slice(0, 5).map((q) => (
                <li
                  key={q.question}
                  className="flex items-center justify-between rounded bg-slate-50 px-2.5 py-1.5"
                >
                  <span className="truncate pr-2 text-slate-700">{q.question}</span>
                  <span className="shrink-0 text-slate-500">
                    {q.count} 次 / {q.buyer_count} 人
                  </span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="py-6 text-center text-xs text-slate-400">暂无高频提问数据</p>
          )}
        </div>
      </section>

      {/* 热门商品 + 话术 TOP5 + 最新告警 */}
      <section className="grid grid-cols-1 gap-4 lg:grid-cols-3">
        <div className="rounded-lg border border-slate-200 bg-white p-4">
          <div className="mb-3 flex items-center justify-between">
            <h2 className="text-sm font-semibold text-slate-800">热门咨询商品</h2>
            <Link to="/rules" className="text-xs text-slate-600 hover:text-slate-900">
              管理资料 →
            </Link>
          </div>
          {overview && overview.hot_items.length > 0 ? (
            <ul className="space-y-2 text-xs">
              {overview.hot_items.map((item) => (
                <li
                  key={item.item_id}
                  className="flex items-center justify-between rounded border border-slate-100 px-2.5 py-2"
                >
                  <div className="min-w-0 pr-2">
                    <div className="truncate font-medium text-slate-800">{item.title}</div>
                    <div className="mt-0.5 text-[11px] text-slate-500">
                      {item.has_notes ? '已填文字' : '缺补充文字'} · 图片 {item.image_count} 张
                    </div>
                  </div>
                  <span className="shrink-0 rounded bg-slate-100 px-2 py-0.5 text-slate-700">
                    {item.buyer_count} 人
                  </span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="py-6 text-center text-xs text-slate-400">暂无商品咨询记录</p>
          )}
        </div>

        <div className="rounded-lg border border-slate-200 bg-white p-4">
          <div className="mb-3 flex items-center justify-between">
            <h2 className="text-sm font-semibold text-slate-800">话术复用 TOP 5</h2>
            <Link to="/learning" className="text-xs text-slate-600 hover:text-slate-900">
              查看全部 →
            </Link>
          </div>
          {playbook.length > 0 ? (
            <ul className="space-y-2 text-xs">
              {playbook.map((entry) => (
                <li key={entry.entry_id} className="rounded border border-slate-100 px-2.5 py-2">
                  <div className="flex items-center justify-between">
                    <span className="font-medium text-slate-800">{entry.trigger}</span>
                    <span className="text-emerald-700">命中 {entry.hits}</span>
                  </div>
                  <p className="mt-0.5 truncate text-slate-500">{entry.reply}</p>
                </li>
              ))}
            </ul>
          ) : (
            <p className="py-6 text-center text-xs text-slate-400">暂无沉淀话术</p>
          )}
        </div>

        <div className="rounded-lg border border-slate-200 bg-white p-4">
          <div className="mb-3 flex items-center justify-between">
            <h2 className="text-sm font-semibold text-slate-800">最新告警与捞人</h2>
            <Link to="/alerts" className="text-xs text-slate-600 hover:text-slate-900">
              全部告警 →
            </Link>
          </div>
          {alerts.length > 0 ? (
            <ul className="space-y-2 text-xs">
              {alerts.map((item, idx) => (
                <li
                  key={`${item.ts}-${item.event}-${idx}`}
                  className="rounded border border-slate-100 px-2.5 py-2"
                >
                  <div className="flex items-center justify-between">
                    <span className="font-medium text-slate-800">{item.kind}</span>
                    <span className="text-[11px] text-slate-400">{formatTime(item.ts)}</span>
                  </div>
                  <p className="mt-0.5 truncate text-slate-600">{item.summary}</p>
                </li>
              ))}
            </ul>
          ) : (
            <p className="py-6 text-center text-xs text-slate-400">暂无告警记录</p>
          )}
        </div>
      </section>

      {/* P3 鱼小铺抓取值 */}
      <section className="rounded-lg border border-slate-200 bg-white p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-sm font-semibold text-slate-800">
              鱼小铺看板（页面抓取值 · 非官方 API）
            </h2>
            <p className="text-xs text-slate-500">
              实验性只读抓取（P3），点击按钮后独立子进程抓取一次，不影响自动回复主链路。
            </p>
          </div>
          <button
            type="button"
            className="rounded-md border border-slate-300 px-3 py-1.5 text-xs text-slate-700 hover:bg-slate-50 disabled:opacity-50"
            disabled={loadingDashboard}
            onClick={() => void handleLoadDashboard()}
          >
            {loadingDashboard ? '抓取中…' : '读取抓取值'}
          </button>
        </div>

        {dashboard && (
          <div className="mt-3 rounded-md bg-slate-50 p-3 text-xs">
            <p className="text-slate-600">
              {dashboard.note}
              {dashboard.fetched_at ? `（抓取时间：${formatTime(dashboard.fetched_at)}）` : ''}
            </p>
            {dashboard.ok && dashboard.metrics.length > 0 ? (
              <div className="mt-2 grid grid-cols-2 gap-2 sm:grid-cols-4">
                {dashboard.metrics.map((m) => (
                  <div key={m.label} className="rounded border border-slate-200 bg-white p-2">
                    <div className="text-slate-500">{m.label}（抓取值）</div>
                    <div className="mt-0.5 text-sm font-semibold text-slate-900">{m.value}</div>
                  </div>
                ))}
              </div>
            ) : dashboard.error ? (
              <p className="mt-2 text-rose-600">{dashboard.error}</p>
            ) : null}
          </div>
        )}
      </section>
    </div>
  );
}
