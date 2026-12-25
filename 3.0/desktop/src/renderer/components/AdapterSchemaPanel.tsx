import { useCallback, useEffect, useState } from 'react';
import type { AdapterFieldSchema, AdapterHealthView } from '../../shared/api';
import { getAdapterSchemas, listAdapters, toggleAdapter } from '../api/adapters';
import { ApiError, toUserMessage } from '../api/errors';
import { toast } from '../stores/toastStore';
import Badge, { StatusDot } from './ui/Badge';
import Button from './ui/Button';

/**
 * Schema 驱动通用接入配置与实例启停面板。
 * 安全约束：is_secret=true 字段仅展示托管状态提示，绝不在渲染层存储或回显密钥明文。
 */
export default function AdapterSchemaPanel() {
  const [adapters, setAdapters] = useState<AdapterHealthView[]>([]);
  const [schemas, setSchemas] = useState<Record<string, AdapterFieldSchema[]>>({});
  const [loading, setLoading] = useState(true);
  const [toggling, setToggling] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async (signal?: AbortSignal): Promise<void> => {
    setLoading(true);
    setError(null);
    try {
      const [listRes, schemaRes] = await Promise.all([
        listAdapters(signal),
        getAdapterSchemas(signal),
      ]);
      setAdapters(listRes.adapters);
      setSchemas(schemaRes.schemas);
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

  const handleToggle = async (item: AdapterHealthView): Promise<void> => {
    setToggling(item.instance_id);
    try {
      const updated = await toggleAdapter(item.instance_id, { enabled: !item.running });
      setAdapters((prev) =>
        prev.map((a) => (a.instance_id === updated.instance_id ? updated : a)),
      );
      toast.success(updated.running ? `已启动 ${updated.instance_id}` : `已停止 ${updated.instance_id}`);
    } catch (err) {
      toast.error(toUserMessage(err));
    } finally {
      setToggling(null);
    }
  };

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between gap-2">
        <div>
          <h3 className="text-sm font-semibold text-slate-900">通用接入配置（Schema 驱动）</h3>
          <p className="mt-0.5 text-xs text-slate-500">
            字段元数据直接来自后端 <span className="font-mono">/api/adapters/schemas</span>；
            密钥字段仅由 Electron safeStorage 托管，不在渲染层回显或保存明文。
          </p>
        </div>
        <Button size="sm" variant="secondary" loading={loading} onClick={() => void load()}>
          刷新状态
        </Button>
      </div>

      {error && (
        <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
          {error}
        </div>
      )}

      {!error && !loading && adapters.length === 0 && (
        <div className="rounded-lg border border-dashed border-slate-200 bg-slate-50 px-4 py-6 text-center text-xs text-slate-500">
          暂无已注册的适配器实例
        </div>
      )}

      <div className="grid gap-3 md:grid-cols-2">
        {adapters.map((adapter) => {
          const fields = schemas[adapter.instance_id] ?? [];
          return (
            <div
              key={adapter.instance_id}
              className="rounded-xl border border-slate-200 bg-white p-4 shadow-card"
            >
              <div className="flex items-center justify-between gap-2">
                <div className="min-w-0">
                  <div className="flex items-center gap-2">
                    <StatusDot
                      tone={adapter.healthy ? 'success' : adapter.running ? 'warning' : 'neutral'}
                      label={`${adapter.instance_id} ${adapter.running ? '运行中' : '已停止'}`}
                    />
                    <span className="truncate font-mono text-sm font-semibold text-slate-900">
                      {adapter.instance_id}
                    </span>
                    <Badge tone="info">{adapter.channel}</Badge>
                  </div>
                  <div className="mt-0.5 text-xs text-slate-500">
                    状态：{adapter.running ? '运行中' : '已停止'}
                    {adapter.detail === 'not_configured'
                      ? ' · 尚未完成凭据配置'
                      : adapter.detail
                        ? ` · ${adapter.detail}`
                        : ''}
                  </div>
                </div>
                {adapter.detail === 'not_configured' && !adapter.running ? (
                  <Badge tone="neutral" title="请先在对应渠道 Tab 完成凭据与目标配置">
                    未配置
                  </Badge>
                ) : (
                  <Button
                    size="sm"
                    variant={adapter.running ? 'secondary' : 'primary'}
                    loading={toggling === adapter.instance_id}
                    onClick={() => void handleToggle(adapter)}
                  >
                    {adapter.running ? '停止' : '启动'}
                  </Button>
                )}
              </div>

              {fields.length > 0 && (
                <div className="mt-3 space-y-2 border-t border-slate-100 pt-3">
                  {fields.map((field) => (
                    <div
                      key={field.key}
                      className="flex items-start justify-between gap-2 text-xs"
                    >
                      <div className="min-w-0">
                        <div className="flex items-center gap-1.5">
                          <span className="font-medium text-slate-700">{field.label}</span>
                          {field.is_secret && <Badge tone="warning">密钥 · safeStorage</Badge>}
                        </div>
                        <div className="font-mono text-[11px] text-slate-400">{field.key}</div>
                        {field.description && (
                          <div className="mt-0.5 text-[11px] text-slate-500">
                            {field.description}
                          </div>
                        )}
                      </div>
                      <Badge tone="neutral">{field.field_type}</Badge>
                    </div>
                  ))}
                </div>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}
