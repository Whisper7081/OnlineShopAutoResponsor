import { useCallback, useEffect, useState, type FormEvent } from 'react';
import type { AdapterFieldSchema, AdapterHealthView } from '../../shared/api';
import {
  ADAPTER_FIELD_TARGETS,
  readAdapterFieldValues,
  type AdapterFieldSnapshotValue,
} from '../../shared/adapterConfig';
import { getDesktopAPI } from '../api/desktop';
import { useAuth } from '../auth/AuthProvider';
import { getAdapterSchemas, listAdapters, toggleAdapter } from '../api/adapters';
import { ApiError, ipcErrorMessage, toUserMessage } from '../api/errors';
import { toast } from '../stores/toastStore';
import Badge, { StatusDot } from './ui/Badge';
import Button from './ui/Button';
import Icon from './ui/Icon';

const OPTION_LABELS: Record<string, Record<string, string>> = {
  XIANYU_BACKEND: {
    mock: 'mock · 本地模拟',
    pyxianyu: 'pyxianyu · 真实通道',
  },
};

const FIELD_TYPE_LABELS: Record<string, string> = {
  string: 'string',
  integer: 'integer',
  number: 'number',
  boolean: 'boolean',
  select: 'select',
  string_list: 'string_list',
};

function fieldTypeLabel(type: string): string {
  return FIELD_TYPE_LABELS[type] ?? type;
}

/**
 * Schema 驱动通用接入配置与实例启停面板。
 * - select 字段渲染为按钮，点击展开模式快捷列表，点选即保存；
 * - string 字段渲染为按钮，点击展开输入区，填写后直接保存；
 * - is_secret=true 字段只显示已配置状态，输入值经主进程 safeStorage 加密保存，不在渲染层留存。
 */
export default function AdapterSchemaPanel({
  onPersisted,
}: {
  /** 保存成功后通知宿主重新读取配置，避免宿主旧状态覆盖刚保存的字段 */
  onPersisted?: () => void | Promise<void>;
} = {}) {
  const api = getDesktopAPI();
  const { session, lock } = useAuth();
  const [adapters, setAdapters] = useState<AdapterHealthView[]>([]);
  const [schemas, setSchemas] = useState<Record<string, AdapterFieldSchema[]>>({});
  const [fieldValues, setFieldValues] = useState<Record<string, AdapterFieldSnapshotValue>>({});
  const [loading, setLoading] = useState(true);
  const [toggling, setToggling] = useState<string | null>(null);
  const [restarting, setRestarting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadValues = useCallback(async (): Promise<void> => {
    if (!api || !session) return;
    const snapshot = await api.config.read(session.token);
    if (snapshot.ok) {
      setFieldValues(readAdapterFieldValues(snapshot.data));
    } else if (snapshot.code === 'unauthorized') {
      await lock();
    } else {
      toast.error(ipcErrorMessage(snapshot.code));
    }
  }, [api, session, lock]);

  const load = useCallback(
    async (signal?: AbortSignal): Promise<void> => {
      setLoading(true);
      setError(null);
      try {
        const [listRes, schemaRes] = await Promise.all([
          listAdapters(signal),
          getAdapterSchemas(signal),
        ]);
        setAdapters(listRes.adapters);
        setSchemas(schemaRes.schemas);
        if (api && session) {
          const snapshot = await api.config.read(session.token);
          if (snapshot.ok) {
            setFieldValues(readAdapterFieldValues(snapshot.data));
          } else if (snapshot.code === 'unauthorized') {
            await lock();
          } else {
            toast.error(ipcErrorMessage(snapshot.code));
          }
        }
      } catch (err) {
        if (err instanceof ApiError && err.kind === 'aborted') return;
        setError(toUserMessage(err));
      } finally {
        if (!signal?.aborted) setLoading(false);
      }
    },
    [api, session, lock],
  );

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

  const handleRestartBackend = async (): Promise<void> => {
    if (!api) return;
    setRestarting(true);
    try {
      const result = await api.backend.restart();
      if (!result.ok) {
        toast.error(`重启后端失败：${ipcErrorMessage(result.code)}`);
      } else if (result.data.phase === 'ready') {
        toast.success('配置已生效，本地服务已重启');
      } else {
        toast.error(`后端未就绪：${result.data.message}`);
      }
    } finally {
      setRestarting(false);
    }
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h3 className="text-sm font-semibold text-slate-900">通用接入配置（Schema 驱动）</h3>
          <p className="mt-0.5 text-xs leading-relaxed text-slate-500">
            点击 <span className="font-mono text-slate-600">select</span> 从快捷列表选择模式，点击{' '}
            <span className="font-mono text-slate-600">string</span> 直接输入并保存。密钥仅由 Electron
            safeStorage 托管，不在渲染层回显或保存明文。
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Button size="sm" variant="secondary" loading={restarting} onClick={() => void handleRestartBackend()}>
            重启后端
          </Button>
          <Button size="sm" variant="secondary" loading={loading} onClick={() => void load()}>
            刷新状态
          </Button>
        </div>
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
              className="rounded-2xl border border-slate-200/80 bg-white p-4 shadow-card"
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
                  <Badge tone="neutral" title="请点击下方字段完成配置，或前往对应渠道页配置">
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
                <div className="mt-3 space-y-1 border-t border-slate-100 pt-2">
                  {fields.map((field) => (
                    <SchemaFieldRow
                      key={field.key}
                      field={field}
                      instanceId={adapter.instance_id}
                      snapshot={fieldValues[field.key]}
                      token={session?.token ?? null}
                      onSaved={loadValues}
                      onPersisted={onPersisted}
                      onUnauthorized={() => void lock()}
                    />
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

interface SchemaFieldRowProps {
  field: AdapterFieldSchema;
  instanceId: string;
  snapshot: AdapterFieldSnapshotValue | undefined;
  token: string | null;
  onSaved: () => Promise<void>;
  onPersisted?: () => void | Promise<void>;
  onUnauthorized: () => void;
}

function SchemaFieldRow({
  field,
  instanceId,
  snapshot,
  token,
  onSaved,
  onPersisted,
  onUnauthorized,
}: SchemaFieldRowProps) {
  const api = getDesktopAPI();
  const [open, setOpen] = useState(false);
  const [editing, setEditing] = useState(false);
  const [input, setInput] = useState('');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState(snapshot?.value ?? '');
  const target = ADAPTER_FIELD_TARGETS[field.key]?.target;
  const isCookie = target?.kind === 'xianyu-cookie';
  const description = isCookie
    ? '仅经本机系统钥匙串保存，校验通过后写入，不在配置或日志中回显。'
    : field.description;
  const interactive = field.field_type === 'select' || field.field_type === 'string';
  const supportsField = target !== undefined && ADAPTER_FIELD_TARGETS[field.key]?.instanceId === instanceId;

  useEffect(() => {
    setSelected(snapshot?.value ?? '');
  }, [snapshot?.value]);

  const saveValue = async (value: string): Promise<boolean> => {
    if (!api || !token) {
      setError('登录会话不可用，请重新验证身份');
      return false;
    }
    setSaving(true);
    setError(null);
    try {
      const result = await api.config.setAdapterField(token, instanceId, field.key, value);
      if (!result.ok) {
        if (result.code === 'unauthorized') onUnauthorized();
        else setError(ipcErrorMessage(result.code));
        return false;
      }
      if (!result.data.ok) {
        setError(result.data.message);
        toast.error(result.data.message);
        return false;
      }
      toast.success(result.data.message);
      await onSaved();
      await onPersisted?.();
      return true;
    } catch {
      setError('保存失败，请稍后重试');
      return false;
    } finally {
      setSaving(false);
    }
  };

  const handleSelect = async (option: string): Promise<void> => {
    if (saving) return;
    if (option === selected) {
      setOpen(false);
      return;
    }
    const previous = selected;
    setSelected(option);
    setOpen(false);
    const ok = await saveValue(option);
    if (!ok) setSelected(previous);
  };

  const handleSaveString = async (event: FormEvent<HTMLFormElement>): Promise<void> => {
    event.preventDefault();
    if (saving) return;
    const trimmed = input.trim();
    const mustHaveValue = field.is_secret || target?.kind === 'secret';
    if (mustHaveValue && !trimmed) {
      setError('请输入要保存的内容');
      return;
    }
    const ok = await saveValue(trimmed);
    if (ok) {
      setInput('');
      setEditing(false);
    }
  };

  const closeEditor = (): void => {
    if (saving) return;
    setEditing(false);
    setInput('');
    setError(null);
  };

  if (!interactive) {
    return (
      <div className="flex items-start justify-between gap-2 py-1.5 text-xs">
        <div className="min-w-0">
          <div className="flex items-center gap-1.5">
            <span className="font-medium text-slate-700">{field.label}</span>
            {field.is_secret && <Badge tone="warning">密钥 · safeStorage</Badge>}
          </div>
          <div className="font-mono text-[11px] text-slate-400">{field.key}</div>
          {description && (
            <div className="mt-0.5 text-[11px] leading-relaxed text-slate-500">
              {description}
            </div>
          )}
        </div>
        <Badge tone="neutral">{fieldTypeLabel(field.field_type)}</Badge>
      </div>
    );
  }

  const selectLabel = selected || '未选择';
  const optionLabels = OPTION_LABELS[field.key] ?? {};
  const buttonLabel = isCookie
    ? '设置 Cookie'
    : field.is_secret
      ? snapshot?.configured
        ? '已配置 · 修改'
        : '设置'
      : snapshot?.configured
        ? snapshot.value
        : '未设置';

  return (
    <div
      className="relative py-2"
      onKeyDown={(event) => {
        if (event.key === 'Escape') {
          setOpen(false);
          if (!saving) closeEditor();
        }
      }}
    >
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="flex items-center gap-1.5">
            <span className="font-medium text-slate-700">{field.label}</span>
            {field.is_secret && (
              <Badge tone="warning">{isCookie ? '密钥 · 系统钥匙串' : '密钥 · safeStorage'}</Badge>
            )}
          </div>
          <div className="font-mono text-[11px] text-slate-400">{field.key}</div>
          {description && (
            <div className="mt-0.5 text-[11px] leading-relaxed text-slate-500">
              {description}
            </div>
          )}
        </div>

        {!supportsField ? (
          <span title="该字段暂不支持在通用接入面板保存" className="shrink-0">
            <Badge tone="neutral">{fieldTypeLabel(field.field_type)}</Badge>
          </span>
        ) : field.field_type === 'select' ? (
          <div className="relative shrink-0">
            <button
              type="button"
              className="inline-flex max-w-[190px] items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 shadow-[0_1px_1px_rgb(15_23_42/0.03)] transition-colors hover:border-accent-300 hover:bg-accent-50/60 hover:text-accent-700 disabled:cursor-not-allowed disabled:opacity-60"
              aria-haspopup="listbox"
              aria-expanded={open}
              aria-label={`${field.label}：${selectLabel}`}
              disabled={saving || !token}
              onClick={() => {
                setError(null);
                setOpen((value) => !value);
              }}
            >
              <span className="truncate">{selectLabel}</span>
              <Icon name="chevronDown" size={13} className={open ? 'rotate-180 transition-transform' : 'transition-transform'} />
            </button>
            {open && (
              <div
                role="listbox"
                aria-label={`${field.label} 可选模式`}
                className="absolute right-0 top-full z-20 mt-1.5 w-56 animate-fade-in-up overflow-hidden rounded-xl border border-slate-200 bg-white p-1 shadow-lift"
              >
                {field.options.length === 0 ? (
                  <div className="px-3 py-2 text-[11px] text-slate-400">暂无可选模式</div>
                ) : (
                  field.options.map((option) => {
                    const active = option === selected;
                    return (
                      <button
                        key={option}
                        type="button"
                        role="option"
                        aria-selected={active}
                        className={
                          active
                            ? 'flex w-full items-center justify-between gap-2 rounded-lg bg-accent-50 px-2.5 py-2 text-left text-xs font-medium text-accent-700'
                            : 'flex w-full items-center justify-between gap-2 rounded-lg px-2.5 py-2 text-left text-xs text-slate-700 transition-colors hover:bg-slate-50'
                        }
                        disabled={saving}
                        onClick={() => void handleSelect(option)}
                      >
                        <span className="min-w-0">
                          <span className="block truncate">{optionLabels[option] ?? option}</span>
                          {(optionLabels[option] ?? option) !== option && (
                            <span className="mt-0.5 block font-mono text-[10px] font-normal text-slate-400">
                              {option}
                            </span>
                          )}
                        </span>
                        {active && <Icon name="check" size={13} strokeWidth={2.2} />}
                      </button>
                    );
                  })
                )}
              </div>
            )}
          </div>
        ) : (
          <button
            type="button"
            className="inline-flex max-w-[190px] shrink-0 items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 shadow-[0_1px_1px_rgb(15_23_42/0.03)] transition-colors hover:border-accent-300 hover:bg-accent-50/60 hover:text-accent-700 disabled:cursor-not-allowed disabled:opacity-60"
            aria-expanded={editing}
            aria-label={`${field.label}：${buttonLabel}，点击${editing ? '收起' : '输入'}`}
            disabled={saving || !token}
            onClick={() => {
              if (editing) closeEditor();
              else {
                setError(null);
                setInput(field.is_secret || isCookie ? '' : (snapshot?.value ?? ''));
                setEditing(true);
              }
            }}
          >
            <span className="truncate">{buttonLabel}</span>
            <Icon name="chevronDown" size={13} className={editing ? 'rotate-180 transition-transform' : 'transition-transform'} />
          </button>
        )}
      </div>

      {field.field_type === 'string' && editing && (
        <form
          className="mt-3 animate-fade-in-up rounded-xl border border-accent-100 bg-accent-50/40 p-2.5"
          onSubmit={(event) => void handleSaveString(event)}
        >
          <label className="block text-[11px] font-medium text-slate-600">
            {isCookie ? '闲鱼 Cookie' : `输入 ${field.label}`}
            <input
              type={field.is_secret || isCookie ? 'password' : 'text'}
              className="input input-sm mt-1 bg-white"
              autoFocus
              autoComplete="off"
              maxLength={4096}
              value={input}
              disabled={saving}
              placeholder={
                isCookie
                  ? '粘贴完整 Cookie，校验通过后写入系统钥匙串，不会回显'
                  : field.is_secret
                    ? '输入新的值（已保存的值不会回显）'
                    : '输入后保存'
              }
              onChange={(event) => setInput(event.target.value)}
            />
          </label>
          <div className="mt-2 flex items-center justify-between gap-2">
            <span className="min-w-0 truncate text-[10px] leading-relaxed text-slate-400">
              {isCookie
                ? 'Cookie 会发送给本机后端校验并写入系统钥匙串。'
                : field.is_secret
                  ? '内容将加密保存在本机系统安全存储中。'
                  : '保存后需要重启后端使新值生效。'}
            </span>
            <span className="flex shrink-0 items-center gap-1.5">
              <button
                type="button"
                className="btn btn-ghost btn-xs"
                disabled={saving}
                onClick={closeEditor}
              >
                取消
              </button>
              <button type="submit" className="btn btn-primary btn-xs" disabled={saving || !token}>
                {saving ? '保存中…' : '保存'}
              </button>
            </span>
          </div>
        </form>
      )}

      {error && (
        <p role="alert" className="mt-2 rounded-lg bg-rose-50 px-2.5 py-1.5 text-[11px] leading-relaxed text-rose-700">
          {error}
        </p>
      )}
    </div>
  );
}
