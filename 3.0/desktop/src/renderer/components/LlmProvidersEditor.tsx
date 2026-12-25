import { useEffect, useRef, useState } from 'react';
import type {
  FetchProviderModelsRequest,
  ProviderModelsResult,
} from '../../shared/config';
import Badge from './ui/Badge';
import Button from './ui/Button';
import Icon from './ui/Icon';

const ROLE_OPTIONS = [
  { value: 'chat_fast', label: 'chat_fast（快速回复）' },
  { value: 'chat_agent', label: 'chat_agent（工具调用）' },
  { value: 'vision', label: 'vision（识图）' },
  { value: 'summary', label: 'summary（总结/压缩）' },
] as const;

const ENV_NAME = /^[A-Z][A-Z0-9_]{0,127}$/;

interface ProviderDraft {
  name: string;
  base_url: string;
  model: string;
  priority: string;
  enabled: boolean;
  api_key_env: string;
  extraBody: string;
  roles: string[];
  raw: Record<string, unknown>;
}

interface ParseResult {
  ok: boolean;
  drafts: ProviderDraft[];
  error: string | null;
}

interface SerializeResult {
  text: string | null;
  error: string | null;
}

interface LlmProvidersEditorProps {
  /** config.llmProvidersJson 的受控值 */
  value: string;
  onChange: (value: string) => void;
  providerKeysInput: Record<string, string>;
  onProviderKeyChange?: (envName: string, value: string) => void;
  configuredKeys?: Record<string, boolean>;
  /** 通过主进程向供应商请求 /models；未提供时“获取模型”按钮禁用 */
  onFetchModels?: (request: FetchProviderModelsRequest) => Promise<ProviderModelsResult>;
}

interface ModelLookupState {
  loading: boolean;
  models: string[];
  message: string | null;
  error: string | null;
}

function parseProviderDrafts(raw: string): ParseResult {
  if (!raw.trim()) return { ok: true, drafts: [], error: null };
  let parsed: unknown;
  try {
    parsed = JSON.parse(raw);
  } catch {
    return { ok: false, drafts: [], error: '供应商原始 JSON 不是合法 JSON' };
  }
  if (!Array.isArray(parsed)) {
    return { ok: false, drafts: [], error: '多供应商配置必须是 JSON 数组' };
  }
  const drafts: ProviderDraft[] = [];
  for (const [index, item] of parsed.entries()) {
    if (typeof item !== 'object' || item === null || Array.isArray(item)) {
      return { ok: false, drafts: [], error: `第 ${index + 1} 个供应商必须是 JSON 对象` };
    }
    const record = item as Record<string, unknown>;
    const rawExtra = record.extra_body;
    let extraBody = '{}';
    if (rawExtra !== undefined) {
      if (typeof rawExtra !== 'object' || rawExtra === null || Array.isArray(rawExtra)) {
        return {
          ok: false,
          drafts: [],
          error: `第 ${index + 1} 个供应商的 extra_body 必须是 JSON 对象`,
        };
      }
      extraBody = JSON.stringify(rawExtra, null, 2);
    }
    const rawRoles = record.roles;
    let roles: string[] = [];
    if (rawRoles !== undefined) {
      if (!Array.isArray(rawRoles) || !rawRoles.every((role) => typeof role === 'string')) {
        return {
          ok: false,
          drafts: [],
          error: `第 ${index + 1} 个供应商的 roles 必须是字符串数组`,
        };
      }
      roles = [...new Set(rawRoles.map((role) => role.trim().toLowerCase()).filter(Boolean))];
    }
    const priorityValue = record.priority;
    const priority =
      typeof priorityValue === 'number' && Number.isFinite(priorityValue)
        ? String(priorityValue)
        : typeof priorityValue === 'string'
          ? priorityValue
          : '100';
    drafts.push({
      name: typeof record.name === 'string' ? record.name : '',
      base_url: typeof record.base_url === 'string' ? record.base_url : '',
      model: typeof record.model === 'string' ? record.model : '',
      priority,
      enabled: record.enabled !== false,
      api_key_env: typeof record.api_key_env === 'string' ? record.api_key_env : '',
      extraBody,
      roles,
      raw: { ...record },
    });
  }
  return { ok: true, drafts, error: null };
}

function serializeProviderDrafts(drafts: ProviderDraft[]): SerializeResult {
  const output: Record<string, unknown>[] = [];
  const seenNames = new Set<string>();
  for (const [index, draft] of drafts.entries()) {
    const prefix = `第 ${index + 1} 个供应商：`;
    const name = draft.name.trim();
    const baseUrl = draft.base_url.trim();
    const model = draft.model.trim();
    const envName = draft.api_key_env.trim();
    if (!name) return { text: null, error: `${prefix}name 不能为空` };
    if (seenNames.has(name)) return { text: null, error: `${prefix}name 重复（${name}）` };
    seenNames.add(name);
    if (!baseUrl) return { text: null, error: `${prefix}base_url 不能为空` };
    if (!model) return { text: null, error: `${prefix}model 不能为空` };
    const priority = Number(draft.priority);
    if (!draft.priority.trim() || !Number.isInteger(priority)) {
      return { text: null, error: `${prefix}priority 必须是整数` };
    }
    if (envName && !ENV_NAME.test(envName)) {
      return {
        text: null,
        error: `${prefix}api_key_env 需为大写字母开头的环境变量名`,
      };
    }
    let extraBody: unknown;
    try {
      extraBody = draft.extraBody.trim() ? JSON.parse(draft.extraBody) : {};
    } catch {
      return { text: null, error: `${prefix}extra_body 不是合法 JSON` };
    }
    if (typeof extraBody !== 'object' || extraBody === null || Array.isArray(extraBody)) {
      return { text: null, error: `${prefix}extra_body 必须是 JSON 对象` };
    }
    const roles = [...new Set(draft.roles.map((role) => role.trim().toLowerCase()).filter(Boolean))];
    // api_key_env 是可选字段：保留用户输入的空值，但不给后端配置补一个空环境变量。
    const provider: Record<string, unknown> = {
      ...draft.raw,
      name,
      base_url: baseUrl,
      model,
      priority,
      enabled: draft.enabled,
      extra_body: extraBody,
      roles,
    };
    if (envName) provider.api_key_env = envName;
    output.push(provider);
  }
  return { text: JSON.stringify(output, null, 2), error: null };
}

/**
 * LLM 供应商可视化编辑器。
 * 与 `config.llmProvidersJson` 双向同步；只处理非敏感配置，独立 Key 输入由主进程加密保存。
 */
export default function LlmProvidersEditor({
  value,
  onChange,
  providerKeysInput,
  onProviderKeyChange,
  configuredKeys,
  onFetchModels,
}: LlmProvidersEditorProps) {
  const initial = parseProviderDrafts(value);
  const [cards, setCards] = useState<ProviderDraft[]>(initial.drafts);
  const [rawDraft, setRawDraft] = useState(value);
  const [rawError, setRawError] = useState<string | null>(initial.error);
  const [cardError, setCardError] = useState<string | null>(null);
  const [modelLookups, setModelLookups] = useState<Record<number, ModelLookupState>>({});
  const lastEmitted = useRef(value);

  useEffect(() => {
    if (value === lastEmitted.current) return;
    lastEmitted.current = value;
    setRawDraft(value);
    const parsed = parseProviderDrafts(value);
    if (parsed.ok) {
      setCards(parsed.drafts);
      setModelLookups({});
      setRawError(null);
      setCardError(null);
    } else {
      setRawError(parsed.error);
    }
  }, [value]);

  const emitCards = (next: ProviderDraft[]): void => {
    setCards(next);
    const result = serializeProviderDrafts(next);
    if (result.error !== null || result.text === null) {
      setCardError(result.error);
      return;
    }
    setCardError(null);
    setRawError(null);
    setRawDraft(result.text);
    lastEmitted.current = result.text;
    onChange(result.text);
  };

  const updateCard = (index: number, patch: Partial<ProviderDraft>): void => {
    emitCards(cards.map((card, i) => (i === index ? { ...card, ...patch } : card)));
  };

  const setLookup = (index: number, next: ModelLookupState | null): void => {
    setModelLookups((prev) => {
      if (next === null) {
        const copy = { ...prev };
        delete copy[index];
        return copy;
      }
      return { ...prev, [index]: next };
    });
  };

  const handleFetchModels = async (index: number): Promise<void> => {
    const card = cards[index];
    if (!card || !onFetchModels) return;
    const baseUrl = card.base_url.trim();
    const envName = card.api_key_env.trim();
    if (!baseUrl) {
      setLookup(index, {
        loading: false,
        models: [],
        message: null,
        error: '请先填写 API 地址（base_url）',
      });
      return;
    }
    if (envName && !ENV_NAME.test(envName)) {
      const looksLikeSecret = /^sk[-_]/i.test(envName);
      setLookup(index, {
        loading: false,
        models: [],
        message: null,
        error: looksLikeSecret
          ? '这里填写的是变量名，不是 sk- 密钥。请改成 DEEPSEEK_API_KEY 这类变量名，并把 sk-... 填到下方独立 API Key 输入框'
          : '请先填写合法的 api_key_env（大写字母开头，只能包含大写字母、数字和下划线），或清空后使用已保存的默认 API Key',
      });
      return;
    }
    const draftKey = envName ? (providerKeysInput[envName] ?? '').trim() : '';
    const request: FetchProviderModelsRequest = { baseUrl };
    if (envName) request.apiKeyEnv = envName;
    if (draftKey) request.apiKey = draftKey;
    setLookup(index, { loading: true, models: [], message: null, error: null });
    try {
      const result = await onFetchModels(request);
      if (!result.ok) {
        setLookup(index, {
          loading: false,
          models: [],
          message: null,
          error: result.message ?? '获取模型失败，请检查 API 地址或密钥',
        });
        return;
      }
      setLookup(index, {
        loading: false,
        models: result.models,
        message: `已获取 ${result.models.length} 个模型，可在下方列表选择`,
        error: null,
      });
    } catch {
      setLookup(index, {
        loading: false,
        models: [],
        message: null,
        error: '获取模型失败，请稍后重试',
      });
    }
  };

  const handleRawChange = (next: string): void => {
    setRawDraft(next);
    lastEmitted.current = next;
    onChange(next);
    const parsed = parseProviderDrafts(next);
    if (parsed.ok) {
      setCards(parsed.drafts);
      setModelLookups({});
      setRawError(null);
      setCardError(null);
    } else {
      setRawError(parsed.error);
    }
  };

  const addProvider = (): void => {
    const used = new Set(cards.map((card) => card.name.trim()));
    const usedEnvNames = new Set(
      cards.map((card) => card.api_key_env.trim()).filter(Boolean),
    );
    let suffix = cards.length + 1;
    while (used.has(`provider-${suffix}`)) suffix += 1;
    let envSuffix = suffix;
    let suggestedEnvName = `PROVIDER_${envSuffix}_API_KEY`;
    while (usedEnvNames.has(suggestedEnvName)) {
      envSuffix += 1;
      suggestedEnvName = `PROVIDER_${envSuffix}_API_KEY`;
    }
    setModelLookups({});
    emitCards([
      ...cards,
      {
        name: `provider-${suffix}`,
        base_url: '',
        model: '',
        priority: '100',
        enabled: true,
        api_key_env: suggestedEnvName,
        extraBody: '{}',
        roles: [],
        raw: {},
      },
    ]);
  };

  const removeProvider = (index: number): void => {
    setModelLookups({});
    emitCards(cards.filter((_, i) => i !== index));
  };

  const toggleRole = (index: number, role: string, checked: boolean): void => {
    const card = cards[index];
    const roles = checked
      ? [...new Set([...card.roles, role])]
      : card.roles.filter((item) => item !== role);
    updateCard(index, { roles });
  };

  const error = rawError ?? cardError;

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <div className="text-xs font-medium text-slate-700">可视化供应商</div>
          <p className="mt-0.5 text-[11px] leading-relaxed text-slate-500">
            按 priority 数字升序尝试，数值越小越优先；roles 全不选表示通用兜底。
          </p>
        </div>
        <Button
          size="sm"
          variant="secondary"
          icon={<Icon name="plus" size={14} />}
          disabled={Boolean(rawError)}
          onClick={addProvider}
        >
          新增供应商
        </Button>
      </div>

      {error && (
        <div
          role="alert"
          className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700"
        >
          {error}
        </div>
      )}

      <fieldset disabled={Boolean(rawError)} className="min-w-0 space-y-3">
        <legend className="sr-only">LLM 供应商列表</legend>
        {cards.length === 0 && (
          <div className="rounded-lg border border-dashed border-slate-200 bg-slate-50 px-3 py-4 text-center text-xs text-slate-500">
            暂无多供应商配置，当前使用上方单供应商字段
          </div>
        )}
        {cards.map((card, index) => {
          const envName = card.api_key_env.trim();
          const envValid = ENV_NAME.test(envName);
          const lookup = modelLookups[index];
          const availableModels = lookup?.models ?? [];
          const modelInList = availableModels.includes(card.model);
          return (
            <section
              key={index}
              aria-label={`供应商 ${card.name || index + 1}`}
              className="rounded-xl border border-slate-200 bg-slate-50/50 p-3.5"
            >
              <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-mono text-xs font-semibold text-slate-800">
                    {card.name || `未命名供应商 ${index + 1}`}
                  </span>
                  {card.roles.length === 0 && <Badge tone="neutral">通用兜底</Badge>}
                  {card.roles.map((role) => (
                    <Badge key={role} tone="brand">
                      {role}
                    </Badge>
                  ))}
                </div>
                <button
                  type="button"
                  className="btn btn-ghost btn-sm text-rose-600"
                  aria-label={`删除供应商 ${card.name || index + 1}`}
                  onClick={() => removeProvider(index)}
                >
                  <Icon name="trash" size={14} />
                  删除
                </button>
              </div>

              <div className="grid gap-3 md:grid-cols-2">
                <label className="block text-xs text-slate-600">
                  供应商名称（name，唯一标识）
                  <input
                    className="input input-sm mt-1"
                    value={card.name}
                    onChange={(event) => updateCard(index, { name: event.target.value })}
                  />
                </label>
                <label className="block text-xs text-slate-600">
                  API 地址（base_url）
                  <input
                    className="input input-sm mt-1"
                    placeholder="https://api.example.com/v1"
                    value={card.base_url}
                    onChange={(event) => updateCard(index, { base_url: event.target.value })}
                  />
                </label>
                <div className="min-w-0">
                  <div className="flex items-end gap-2">
                    <label className="block min-w-0 flex-1 text-xs text-slate-600">
                      模型（model）
                      <input
                        className="input input-sm mt-1 w-full"
                        value={card.model}
                        onChange={(event) => updateCard(index, { model: event.target.value })}
                      />
                    </label>
                    <Button
                      size="sm"
                      variant="secondary"
                      className="shrink-0"
                      loading={Boolean(lookup?.loading)}
                      disabled={!onFetchModels}
                      title={
                        onFetchModels
                          ? '通过供应商的 /models 接口自动获取可用模型'
                          : '当前环境不支持自动获取模型'
                      }
                      onClick={() => void handleFetchModels(index)}
                    >
                      {lookup?.loading ? '获取中…' : '获取模型'}
                    </Button>
                  </div>
                  {availableModels.length > 0 && (
                    <div className="mt-1.5">
                      <select
                        aria-label={`选择 ${card.name || `供应商 ${index + 1}`} 的模型`}
                        className="input input-sm bg-white"
                        value={modelInList ? card.model : ''}
                        onChange={(event) => {
                          if (event.target.value) {
                            updateCard(index, { model: event.target.value });
                          }
                        }}
                      >
                        <option value="" disabled>
                          {modelInList ? `当前模型：${card.model}` : '请选择模型'}
                        </option>
                        {availableModels.map((model) => (
                          <option key={model} value={model}>
                            {model}
                          </option>
                        ))}
                      </select>
                      {!modelInList && card.model.trim() && (
                        <p className="mt-1 text-[11px] leading-relaxed text-amber-700">
                          当前填写的模型不在返回列表中，可继续手动填写或从列表选择。
                        </p>
                      )}
                    </div>
                  )}
                  {lookup?.message && (
                    <p className="mt-1 text-[11px] leading-relaxed text-emerald-700">
                      {lookup.message}
                    </p>
                  )}
                  {lookup?.error && (
                    <p role="alert" className="mt-1 text-[11px] leading-relaxed text-rose-700">
                      {lookup.error}
                    </p>
                  )}
                </div>
                <div className="grid grid-cols-2 gap-3">
                  <label className="block text-xs text-slate-600">
                    优先级（priority）
                    <input
                      type="number"
                      step={1}
                      className="input input-sm mt-1"
                      value={card.priority}
                      onChange={(event) => updateCard(index, { priority: event.target.value })}
                    />
                  </label>
                  <label className="flex items-end gap-2 pb-1.5 text-xs text-slate-600">
                    <input
                      type="checkbox"
                      checked={card.enabled}
                      onChange={(event) => updateCard(index, { enabled: event.target.checked })}
                    />
                    <span>启用该供应商</span>
                  </label>
                </div>
                <div className="block text-xs text-slate-600">
                  <label className="block">
                    API Key 变量名（api_key_env，不是 sk- 密钥）
                    <input
                      className="input input-sm mt-1 font-mono"
                      placeholder="例如 DEEPSEEK_API_KEY"
                      value={card.api_key_env}
                      onChange={(event) => updateCard(index, { api_key_env: event.target.value })}
                    />
                  </label>
                  <p className="mt-1 text-[11px] leading-relaxed text-slate-400">
                    这里只填环境变量名（大写字母、数字、下划线）；真正的 sk-... API Key 请填到下方“独立 API Key”密码框。
                  </p>
                  {envName && !envValid && (
                    <p className="mt-1 text-[11px] leading-relaxed text-amber-700">
                      {/^sk[-_]/i.test(envName)
                        ? '检测到你把 sk- 密钥填到了变量名里。变量名请改成 DEEPSEEK_API_KEY 这类名称，实际 sk-... 密钥填到下方独立 API Key 输入框。'
                        : '变量名需以大写字母开头，只能包含大写字母、数字和下划线，例如 DEEPSEEK_API_KEY。'}
                    </p>
                  )}
                </div>
                <label className="block text-xs text-slate-600">
                  厂商附加参数（extra_body，可选 JSON 对象）
                  <textarea
                    rows={2}
                    className="input input-sm mt-1 font-mono"
                    placeholder='{"thinking": {"type": "disabled"}}'
                    value={card.extraBody}
                    onChange={(event) => updateCard(index, { extraBody: event.target.value })}
                  />
                </label>
              </div>

              <div className="mt-3">
                <div className="mb-1.5 text-xs text-slate-600">能力角色（roles）</div>
                <div className="flex flex-wrap gap-x-4 gap-y-2">
                  {ROLE_OPTIONS.map((role) => (
                    <label key={role.value} className="flex items-center gap-1.5 text-xs text-slate-600">
                      <input
                        type="checkbox"
                        checked={card.roles.includes(role.value)}
                        onChange={(event) =>
                          toggleRole(index, role.value, event.target.checked)
                        }
                      />
                      <span>{role.label}</span>
                    </label>
                  ))}
                </div>
                <p className="mt-1 text-[11px] text-slate-400">全不选 = 通用兜底。</p>
              </div>

              {envValid && (
                <label className="mt-3 block text-xs text-slate-600">
                  {envName} 独立 API Key（状态：
                  {configuredKeys?.[envName] ? '已配置' : '未配置'}）
                  <input
                    type="password"
                    autoComplete="off"
                    className="input input-sm mt-1"
                    placeholder="留空表示不修改"
                    value={providerKeysInput[envName] ?? ''}
                    onChange={(event) => onProviderKeyChange?.(envName, event.target.value)}
                  />
                </label>
              )}
              {envName && !envValid && (
                <p className="mt-2 text-[11px] text-amber-700">
                  填写合法的变量名后，可在此为该供应商设置独立加密 API Key。
                </p>
              )}
            </section>
          );
        })}
      </fieldset>

      <details className="rounded-lg border border-slate-200 bg-slate-50/70 p-3">
        <summary className="cursor-pointer text-xs font-medium text-slate-700">
          展开查看/编辑原始 JSON（高级）
        </summary>
        <p className="mt-2 text-[11px] text-slate-500">
          卡片与原始 JSON 双向同步；JSON 不合法时卡片编辑会暂时锁定，修正后自动恢复。
        </p>
        <textarea
          aria-label="多供应商配置 JSON 数组"
          rows={6}
          spellCheck={false}
          className="input mt-2 font-mono text-xs"
          placeholder='[{"name":"deepseek","base_url":"...","model":"...","priority":1}]'
          value={rawDraft}
          onChange={(event) => handleRawChange(event.target.value)}
        />
      </details>
    </div>
  );
}
