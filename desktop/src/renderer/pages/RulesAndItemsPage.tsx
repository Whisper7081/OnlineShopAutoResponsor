import { useCallback, useEffect, useState, type FormEvent } from 'react';
import type {
  DashboardResponse,
  HealthResponse,
  ItemView,
  MonitorQuestionsResponse,
  RulesReloadResponse,
} from '../../shared/api';
import { ApiError, toUserMessage } from '../api/errors';
import {
  getDashboard,
  getHealth,
  getItemInfo,
  getMonitorQuestions,
  reloadRules,
} from '../api/rules';
import ConfirmDialog from '../components/ConfirmDialog';
import ItemKnowledgeBoard from '../components/ItemKnowledgeBoard';
import { toast } from '../stores/toastStore';
import { formatTime } from '../utils/format';

/**
 * 页面 5：商品信息与规则管理（AGENTS.md §11.5）
 * - 回复规则：展示当前 sha256 与运行概览，支持二次确认热重载并记录重载历史；
 * - 商品详情：只读查询 `/api/items/{item_id}`，拿不到时明确提示，绝不编造字段。
 */
export default function RulesAndItemsPage() {
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [loadingHealth, setLoadingHealth] = useState(true);
  const [confirmReload, setConfirmReload] = useState(false);
  const [reloading, setReloading] = useState(false);
  const [history, setHistory] = useState<RulesReloadResponse[]>([]);

  const [itemIdInput, setItemIdInput] = useState('');
  const [searchingItem, setSearchingItem] = useState(false);
  const [item, setItem] = useState<ItemView | null>(null);
  const [itemNotFound, setItemNotFound] = useState(false);

  const [monitorDays, setMonitorDays] = useState(7);
  const [monitorItemId, setMonitorItemId] = useState('');
  const [loadingMonitor, setLoadingMonitor] = useState(false);
  const [monitorDisabled, setMonitorDisabled] = useState(false);
  const [monitorReport, setMonitorReport] = useState<MonitorQuestionsResponse | null>(null);
  const [dashboard, setDashboard] = useState<DashboardResponse | null>(null);
  const [loadingDashboard, setLoadingDashboard] = useState(false);

  const loadHealth = useCallback(async (signal?: AbortSignal): Promise<void> => {
    setLoadingHealth(true);
    try {
      setHealth(await getHealth(signal));
    } catch (error) {
      if (error instanceof ApiError && error.kind === 'aborted') return;
      toast.error(toUserMessage(error));
    } finally {
      if (!signal?.aborted) setLoadingHealth(false);
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void loadHealth(controller.signal);
    return () => controller.abort();
  }, [loadHealth]);

  const handleReload = async (): Promise<void> => {
    setReloading(true);
    try {
      const result = await reloadRules();
      setHistory((prev) => [result, ...prev]);
      setHealth((prev) => (prev ? { ...prev, rules_sha256: result.sha256 } : prev));
      toast.success('回复规则已重新加载，下一次生成即生效');
    } catch (error) {
      toast.error(toUserMessage(error));
    } finally {
      setReloading(false);
      setConfirmReload(false);
    }
  };

  const handleSearchItem = async (event: FormEvent<HTMLFormElement>): Promise<void> => {
    event.preventDefault();
    const id = itemIdInput.trim();
    if (!id) {
      toast.error('请输入商品 ID');
      return;
    }
    setSearchingItem(true);
    setItemNotFound(false);
    try {
      setItem(await getItemInfo(id));
    } catch (error) {
      setItem(null);
      if (error instanceof ApiError && error.status === 404) {
        setItemNotFound(true);
      } else {
        toast.error(toUserMessage(error));
      }
    } finally {
      setSearchingItem(false);
    }
  };

  const handleAnalyzeQuestions = async (event?: FormEvent<HTMLFormElement>): Promise<void> => {
    event?.preventDefault();
    setLoadingMonitor(true);
    setMonitorDisabled(false);
    try {
      const report = await getMonitorQuestions({
        days: monitorDays,
        limit: 20,
        itemId: monitorItemId || undefined,
      });
      setMonitorReport(report);
    } catch (error) {
      setMonitorReport(null);
      if (error instanceof ApiError && error.status === 503) {
        setMonitorDisabled(true);
      } else {
        toast.error(toUserMessage(error));
      }
    } finally {
      setLoadingMonitor(false);
    }
  };

  const handleLoadDashboard = async (): Promise<void> => {
    setLoadingDashboard(true);
    try {
      setDashboard(await getDashboard());
    } catch (error) {
      setDashboard(null);
      toast.error(toUserMessage(error));
    } finally {
      setLoadingDashboard(false);
    }
  };

  return (
    <div className="mx-auto max-w-4xl space-y-5">
      <header>
        <h1 className="text-lg font-semibold">商品信息与规则管理</h1>
        <p className="text-xs text-slate-500">
          热重载 <code className="rounded bg-slate-100 px-1">agent/reply-rules.md</code>{' '}
          并查看版本记录；按商品 ID 只读查询通道返回的商品详情。
        </p>
      </header>

      <section className="rounded-lg border border-slate-200 bg-white p-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-sm font-semibold text-slate-800">客服回复规则</h2>
            <p className="mt-1 text-xs text-slate-500">
              当前规则 SHA-256：
              <span className="ml-1 font-mono text-slate-800">
                {health?.rules_sha256 ?? (loadingHealth ? '加载中…' : '—')}
              </span>
            </p>
          </div>
          <div className="flex gap-2">
            <button
              type="button"
              className="rounded-md border border-slate-300 px-3 py-1.5 text-xs text-slate-700 hover:bg-slate-50 disabled:opacity-50"
              disabled={loadingHealth}
              onClick={() => void loadHealth()}
            >
              刷新
            </button>
            <button
              type="button"
              className="rounded-md bg-slate-900 px-3 py-1.5 text-xs text-white hover:bg-slate-700 disabled:opacity-50"
              disabled={reloading}
              onClick={() => setConfirmReload(true)}
            >
              {reloading ? '重载中…' : '重新加载规则'}
            </button>
          </div>
        </div>

        {health && (
          <div className="mt-4 grid grid-cols-2 gap-3 border-t border-slate-100 pt-4 text-xs sm:grid-cols-5">
            <div className="rounded bg-slate-50 p-2.5">
              <div className="text-slate-500">闲鱼通道</div>
              <div className="mt-0.5 font-mono text-slate-800">{health.xianyu_backend}</div>
            </div>
            <div className="rounded bg-slate-50 p-2.5">
              <div className="text-slate-500">会话存储</div>
              <div className="mt-0.5 font-mono text-slate-800">{health.session_backend}</div>
            </div>
            <div className="rounded bg-slate-50 p-2.5">
              <div className="text-slate-500">激活模型</div>
              <div className="mt-0.5 font-mono text-slate-800">{health.llm_active}</div>
            </div>
            <div className="rounded bg-slate-50 p-2.5">
              <div className="text-slate-500">QQ 通知</div>
              <div className="mt-0.5 text-slate-800">{health.qq_configured ? '已配置' : '未配置'}</div>
            </div>
            <div className="rounded bg-slate-50 p-2.5">
              <div className="text-slate-500">本地学习</div>
              <div className="mt-0.5 text-slate-800">{health.learning_enabled ? '已开启' : '未开启'}</div>
            </div>
          </div>
        )}

        {history.length > 0 && (
          <div className="mt-4 border-t border-slate-100 pt-3">
            <h3 className="mb-2 text-xs font-medium text-slate-500">本次重载记录</h3>
            <ul className="space-y-1.5 text-xs">
              {history.map((entry, idx) => (
                <li
                  key={`${entry.loaded_at}-${idx}`}
                  className="flex flex-wrap items-center justify-between gap-2 rounded bg-slate-50 px-3 py-1.5"
                >
                  <span className="font-mono text-slate-800">{entry.sha256}</span>
                  <span className="text-slate-500">{formatTime(entry.loaded_at)}</span>
                </li>
              ))}
            </ul>
          </div>
        )}
      </section>

      <ItemKnowledgeBoard />

      <section className="rounded-lg border border-slate-200 bg-white p-5">
        <h2 className="text-sm font-semibold text-slate-800">商品详情快速查询（只读）</h2>
        <form className="mt-3 flex gap-2" onSubmit={(e) => void handleSearchItem(e)}>
          <label className="sr-only" htmlFor="item-id-input">
            商品 ID
          </label>
          <input
            id="item-id-input"
            className="flex-1 rounded-md border border-slate-300 px-3 py-1.5 text-sm text-slate-900"
            placeholder="输入闲鱼商品 ID"
            value={itemIdInput}
            maxLength={100}
            onChange={(e) => setItemIdInput(e.target.value)}
          />
          <button
            type="submit"
            className="rounded-md bg-slate-900 px-4 py-1.5 text-sm text-white hover:bg-slate-700 disabled:opacity-50"
            disabled={searchingItem}
          >
            {searchingItem ? '查询中…' : '查询商品'}
          </button>
        </form>

        {itemNotFound && (
          <p className="mt-4 rounded bg-amber-50 px-3 py-2 text-xs text-amber-800">
            未找到该商品或当前通道无法获取（不编造商品属性）。
          </p>
        )}

        {item && (
          <div className="mt-4 space-y-3 rounded-md border border-slate-200 bg-slate-50 p-4 text-sm">
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <div className="font-semibold text-slate-900">{item.title || '（无标题）'}</div>
              <div className="font-mono text-xs text-slate-500">ID: {item.item_id}</div>
            </div>
            <div className="flex flex-wrap gap-4 text-xs text-slate-600">
              <span>价格：{item.price || '—'}</span>
              <span>成色：{item.condition || '—'}</span>
            </div>
            {item.description && (
              <p className="whitespace-pre-wrap rounded bg-white p-3 text-xs text-slate-700">
                {item.description}
              </p>
            )}
            {Object.keys(item.attributes).length > 0 && (
              <div className="flex flex-wrap gap-1.5">
                {Object.entries(item.attributes).map(([k, v]) => (
                  <span
                    key={k}
                    className="rounded border border-slate-200 bg-white px-2 py-0.5 text-xs text-slate-700"
                  >
                    {k}：{v}
                  </span>
                ))}
              </div>
            )}
            {item.image_urls.length > 0 && (
              <div className="text-xs text-slate-500">商品图片：{item.image_urls.length} 张</div>
            )}
          </div>
        )}
      </section>

      <section className="rounded-lg border border-slate-200 bg-white p-5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-sm font-semibold text-slate-800">高频问题与规则缺口（监控聚合）</h2>
            <p className="mt-0.5 text-xs text-slate-500">
              从本地互动流水统计买家常问问题，反挖回复规则与商品详情的覆盖缺口。
            </p>
          </div>
        </div>
        <form
          className="mt-3 flex flex-wrap items-end gap-2"
          onSubmit={(e) => void handleAnalyzeQuestions(e)}
        >
          <label className="flex flex-col text-xs text-slate-600">
            统计窗口
            <select
              className="mt-1 rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-sm text-slate-900"
              value={monitorDays}
              onChange={(e) => setMonitorDays(Number(e.target.value))}
            >
              <option value={7}>最近 7 天</option>
              <option value={14}>最近 14 天</option>
              <option value={30}>最近 30 天</option>
            </select>
          </label>
          <label className="flex flex-1 flex-col text-xs text-slate-600">
            对比商品 ID（可选，检查商品详情是否覆盖）
            <input
              className="mt-1 rounded-md border border-slate-300 px-3 py-1.5 text-sm text-slate-900"
              placeholder="留空仅检查回复规则覆盖情况"
              value={monitorItemId}
              maxLength={100}
              onChange={(e) => setMonitorItemId(e.target.value)}
            />
          </label>
          <button
            type="submit"
            className="rounded-md bg-slate-900 px-4 py-1.5 text-sm text-white hover:bg-slate-700 disabled:opacity-50"
            disabled={loadingMonitor}
          >
            {loadingMonitor ? '分析中…' : '分析高频问题'}
          </button>
        </form>

        {monitorDisabled && (
          <p className="mt-3 rounded bg-amber-50 px-3 py-2 text-xs text-amber-800">
            需先在「系统设置 → 通用配置」开启本地学习模块并重启后端后，才能聚合高频问题。
          </p>
        )}

        {monitorReport && (
          <div className="mt-4 space-y-3">
            <div className="flex flex-wrap gap-4 text-xs text-slate-600">
              <span>扫描消息：{monitorReport.scanned_messages} 条</span>
              <span>提问消息：{monitorReport.question_messages} 条</span>
              <span>发现缺口：{monitorReport.gaps.length} 项</span>
              {monitorReport.item_id && (
                <span>
                  对比商品：{monitorReport.item_found ? '已获取详情' : '未找到该商品'}
                </span>
              )}
            </div>

            {monitorReport.gaps.length > 0 && (
              <div className="rounded-md border border-amber-200 bg-amber-50 p-3">
                <div className="mb-1.5 text-xs font-medium text-amber-900">
                  建议补充到回复规则 / 商品详情的主题缺口
                </div>
                <div className="flex flex-wrap gap-1.5">
                  {monitorReport.gaps.map((gap) => (
                    <span
                      key={gap.topic}
                      className="rounded bg-white px-2 py-0.5 text-xs text-amber-900 shadow-sm"
                    >
                      {gap.topic}（{gap.question_count} 次
                      {!gap.rules_covered ? ' · 规则未覆盖' : ''}
                      {gap.item_covered === false ? ' · 商品未覆盖' : ''}）
                    </span>
                  ))}
                </div>
              </div>
            )}

            {monitorReport.questions.length > 0 ? (
              <div className="overflow-auto rounded-md border border-slate-200">
                <table className="w-full text-left text-xs">
                  <thead className="bg-slate-50 text-slate-500">
                    <tr>
                      <th className="px-3 py-2">高频问题</th>
                      <th className="px-3 py-2">次数</th>
                      <th className="px-3 py-2">买家数</th>
                      <th className="px-3 py-2">关联主题</th>
                    </tr>
                  </thead>
                  <tbody>
                    {monitorReport.questions.map((q, idx) => (
                      <tr key={`${q.question}-${idx}`} className="border-t border-slate-100">
                        <td className="px-3 py-2 text-slate-800">{q.question}</td>
                        <td className="px-3 py-2">{q.count}</td>
                        <td className="px-3 py-2">{q.buyer_count}</td>
                        <td className="px-3 py-2 text-slate-500">
                          {q.topics.length > 0 ? q.topics.join('、') : '—'}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <p className="text-xs text-slate-400">该时间窗口内暂无高频提问记录。</p>
            )}
          </div>
        )}
      </section>

      <section className="rounded-lg border border-slate-200 bg-white p-5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-sm font-semibold text-slate-800">
              鱼小铺看板（P3 · 只读抓取，@experimental）
            </h2>
            <p className="mt-0.5 text-xs text-slate-500">
              独立进程抓取看板页面，数值为抓取值，不是闲鱼官方 API 数据，也不驱动任何自动决策。
            </p>
          </div>
          <button
            type="button"
            className="rounded-md border border-slate-300 px-3 py-1.5 text-xs text-slate-700 hover:bg-slate-50 disabled:opacity-50"
            disabled={loadingDashboard}
            onClick={() => void handleLoadDashboard()}
          >
            {loadingDashboard ? '抓取中…' : '读取看板'}
          </button>
        </div>

        {dashboard && !dashboard.ok && (
          <p className="mt-3 rounded bg-amber-50 px-3 py-2 text-xs text-amber-800">
            未获取到看板数据：{dashboard.error || '未知原因'}（{dashboard.note}）
          </p>
        )}

        {dashboard && dashboard.ok && (
          <div className="mt-4 space-y-3">
            <div className="flex flex-wrap gap-4 text-xs text-slate-500">
              <span>标题：{dashboard.title || '—'}</span>
              <span>抓取时间：{formatTime(dashboard.fetched_at)}</span>
              <span>{dashboard.note}</span>
            </div>
            {dashboard.metrics.length > 0 && (
              <div className="flex flex-wrap gap-2">
                {dashboard.metrics.map((metric) => (
                  <div
                    key={metric.label}
                    className="rounded-md border border-slate-200 bg-slate-50 px-3 py-1.5"
                  >
                    <div className="text-[11px] text-slate-500">{metric.label}</div>
                    <div className="font-mono text-sm text-slate-900">{metric.value}</div>
                  </div>
                ))}
              </div>
            )}
            {dashboard.metrics.length === 0 && (
              <p className="text-xs text-slate-400">
                未在页面文本中识别到常见指标名，以下为页面摘要。
              </p>
            )}
            {dashboard.text_excerpt && (
              <pre className="max-h-48 overflow-auto whitespace-pre-wrap rounded bg-slate-50 p-3 text-xs text-slate-600">
                {dashboard.text_excerpt}
              </pre>
            )}
          </div>
        )}
      </section>

      <ConfirmDialog
        open={confirmReload}
        title="重新加载回复规则？"
        confirmLabel="确认重载"
        loading={reloading}
        onConfirm={() => void handleReload()}
        onCancel={() => setConfirmReload(false)}
      >
        将立即重新读取磁盘上的回复规则文件并刷新 Agent 提示词，下一次自动回复立即生效。
      </ConfirmDialog>
    </div>
  );
}
