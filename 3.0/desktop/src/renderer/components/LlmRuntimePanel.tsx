import { useCallback, useEffect, useState } from 'react';
import type {
  LlmTestResponse,
  ProviderStatusView,
  ProvidersResponse,
} from '../../shared/api';
import { ApiError, toUserMessage } from '../api/errors';
import { getLlmProviders, switchLlmProvider, testLlmProvider } from '../api/settings';
import { toast } from '../stores/toastStore';
import Badge, { StatusDot } from './ui/Badge';
import Button from './ui/Button';
import Icon from './ui/Icon';

interface TestState {
  loading: boolean;
  result?: LlmTestResponse;
  requestError?: string;
}

interface LlmRuntimePanelProps {
  /** 切换成功后通知外层同步运行态 */
  onChanged?: (providers: ProvidersResponse) => void;
}

/**
 * LLM 运行态列表：展示激活状态、角色、失败计数与最近错误，
 * 并直接支持运行时切换和单模型连通性测试。
 */
export default function LlmRuntimePanel({ onChanged }: LlmRuntimePanelProps) {
  const [providers, setProviders] = useState<ProvidersResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [switching, setSwitching] = useState<string | null>(null);
  const [tests, setTests] = useState<Record<string, TestState>>({});

  const load = useCallback(async (signal?: AbortSignal): Promise<void> => {
    setLoading(true);
    setError(null);
    try {
      const result = await getLlmProviders(signal);
      setProviders(result);
    } catch (err) {
      if (err instanceof ApiError && err.kind === 'aborted') return;
      setError(toUserMessage(err));
    } finally {
      if (!signal?.aborted) setLoading(false);
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void load(controller.signal);
    return () => controller.abort();
  }, [load]);

  const handleSwitch = async (provider: ProviderStatusView): Promise<void> => {
    setSwitching(provider.name);
    try {
      const updated = await switchLlmProvider(provider.name);
      setProviders(updated);
      onChanged?.(updated);
      toast.success(`已切换默认模型供应商为 ${updated.active}`);
    } catch (err) {
      toast.error(toUserMessage(err));
    } finally {
      setSwitching(null);
    }
  };

  const handleTest = async (provider: ProviderStatusView): Promise<void> => {
    setTests((prev) => ({
      ...prev,
      [provider.name]: { ...prev[provider.name], loading: true, requestError: undefined },
    }));
    try {
      const result = await testLlmProvider(provider.name);
      setTests((prev) => ({
        ...prev,
        [provider.name]: { loading: false, result },
      }));
    } catch (err) {
      setTests((prev) => ({
        ...prev,
        [provider.name]: {
          loading: false,
          requestError: toUserMessage(err),
        },
      }));
    }
  };

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <div className="text-xs font-medium text-slate-700">
            运行态供应商
            {providers && (
              <span className="ml-2 font-normal text-slate-500">
                当前激活：
                <span className="font-mono font-medium text-slate-700">{providers.active}</span>
              </span>
            )}
          </div>
          <p className="mt-0.5 text-[11px] text-slate-500">
            切换只改变当前运行态（写审计），不会改写已保存配置；测试连接不会消耗对话历史。
          </p>
        </div>
        <Button
          size="sm"
          variant="secondary"
          icon={<Icon name="refresh" size={14} />}
          loading={loading}
          onClick={() => void load()}
        >
          刷新运行态
        </Button>
      </div>

      {error && (
        <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
          {error}
        </div>
      )}

      {!error && !loading && providers && providers.providers.length === 0 && (
        <div className="rounded-lg border border-dashed border-slate-200 bg-slate-50 px-3 py-4 text-xs text-slate-500">
          {providers.active === 'injected'
            ? '当前使用注入的 LLM 客户端，无运行态供应商可切换。'
            : '暂无运行态供应商，请先完成模型配置并重启后端。'}
        </div>
      )}

      <div className="space-y-2">
        {providers?.providers.map((provider) => {
          const test = tests[provider.name];
          return (
            <article
              key={provider.name}
              aria-label={`运行态供应商 ${provider.name}`}
              className="rounded-xl border border-slate-200 bg-white px-3.5 py-3"
            >
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div className="min-w-0">
                  <div className="flex flex-wrap items-center gap-2">
                    <StatusDot
                      tone={provider.active ? 'success' : 'neutral'}
                      label={provider.active ? `${provider.name} 当前激活` : `${provider.name} 未激活`}
                    />
                    <span className="font-mono text-sm font-semibold text-slate-900">
                      {provider.name}
                    </span>
                    {provider.active && <Badge tone="success">当前激活</Badge>}
                    <span className="text-xs text-slate-500">{provider.model}</span>
                  </div>
                  <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
                    {provider.roles && provider.roles.length > 0 ? (
                      provider.roles.map((role) => (
                        <Badge key={role} tone="brand">
                          {role}
                        </Badge>
                      ))
                    ) : (
                      <Badge tone="neutral">通用兜底</Badge>
                    )}
                    <span
                      className={
                        provider.failures > 0
                          ? 'text-[11px] text-rose-600'
                          : 'text-[11px] text-slate-500'
                      }
                    >
                      失败 {provider.failures} 次
                    </span>
                  </div>
                  {provider.last_error && (
                    <div className="mt-1.5 text-[11px] leading-relaxed text-rose-600">
                      最近错误（已脱敏）：{provider.last_error}
                    </div>
                  )}
                </div>

                <div className="flex shrink-0 flex-wrap gap-2">
                  <Button
                    size="sm"
                    variant="secondary"
                    loading={test?.loading}
                    onClick={() => void handleTest(provider)}
                  >
                    测试连接
                  </Button>
                  <Button
                    size="sm"
                    variant={provider.active ? 'secondary' : 'primary'}
                    loading={switching === provider.name}
                    disabled={provider.active}
                    onClick={() => void handleSwitch(provider)}
                  >
                    {provider.active ? '当前使用' : '切换'}
                  </Button>
                </div>
              </div>

              {test?.result && (
                <div
                  role="status"
                  className={
                    test.result.ok
                      ? 'mt-2 rounded-md bg-emerald-50 px-2 py-1 text-xs text-emerald-700'
                      : 'mt-2 rounded-md bg-rose-50 px-2 py-1 text-xs text-rose-700'
                  }
                >
                  {test.result.ok
                    ? `OK · ${test.result.latency_ms}ms`
                    : `连接失败 · ${test.result.detail}`}
                </div>
              )}
              {test?.requestError && (
                <div className="mt-2 rounded-md bg-rose-50 px-2 py-1 text-xs text-rose-700">
                  测试请求失败：{test.requestError}
                </div>
              )}
            </article>
          );
        })}
      </div>
    </div>
  );
}
