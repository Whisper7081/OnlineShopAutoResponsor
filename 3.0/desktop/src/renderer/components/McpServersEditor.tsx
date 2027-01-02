import { useEffect, useRef, useState } from 'react';
import Badge from './ui/Badge';
import Button from './ui/Button';
import Icon from './ui/Icon';

const SERVER_NAME = /^[A-Za-z0-9_-]{1,24}$/;
const ENV_NAME = /^[A-Z][A-Z0-9_]{0,127}$/;

interface McpServerDraft {
  name: string;
  transport: 'http' | 'stdio';
  url: string;
  commandLines: string;
  enabled: boolean;
  timeoutSeconds: string;
  allowedTools: string;
  writeTools: string;
  readTools: string;
  authHeaderEnv: string;
  raw: Record<string, unknown>;
}

interface ParseResult {
  ok: boolean;
  drafts: McpServerDraft[];
  error: string | null;
}

interface SerializeResult {
  text: string | null;
  error: string | null;
}

interface McpServersEditorProps {
  /** config.mcpServersJson 的受控值 */
  value: string;
  onChange: (value: string) => void;
  authHeadersInput: Record<string, string>;
  onAuthHeaderChange?: (envName: string, value: string) => void;
  configuredHeaders?: Record<string, boolean>;
}

function splitList(raw: string): string[] {
  return [...new Set(raw.split(/[\n,，]+/).map((item) => item.trim()).filter(Boolean))];
}

function parseMcpServerDrafts(raw: string): ParseResult {
  if (!raw.trim()) return { ok: true, drafts: [], error: null };
  let parsed: unknown;
  try {
    parsed = JSON.parse(raw);
  } catch {
    return { ok: false, drafts: [], error: 'MCP Server 原始 JSON 不是合法 JSON' };
  }
  if (!Array.isArray(parsed)) {
    return { ok: false, drafts: [], error: 'MCP Server 配置必须是 JSON 数组' };
  }
  const drafts: McpServerDraft[] = [];
  for (const [index, item] of parsed.entries()) {
    if (typeof item !== 'object' || item === null || Array.isArray(item)) {
      return { ok: false, drafts: [], error: `第 ${index + 1} 个 MCP Server 必须是 JSON 对象` };
    }
    const record = item as Record<string, unknown>;
    const command = Array.isArray(record.command)
      ? record.command.filter((part): part is string => typeof part === 'string').join('\n')
      : '';
    const allowed = Array.isArray(record.allowed_tools)
      ? record.allowed_tools
          .filter((part): part is string => typeof part === 'string')
          .join(', ')
      : '';
    const writeTools = Array.isArray(record.write_tools)
      ? record.write_tools
          .filter((part): part is string => typeof part === 'string')
          .join(', ')
      : '';
    const timeoutValue = record.timeout_seconds;
    const timeoutSeconds =
      typeof timeoutValue === 'number' && Number.isFinite(timeoutValue)
        ? String(timeoutValue)
        : typeof timeoutValue === 'string'
          ? timeoutValue
          : '10';
    drafts.push({
      name: typeof record.name === 'string' ? record.name : '',
      transport: record.transport === 'stdio' ? 'stdio' : 'http',
      url: typeof record.url === 'string' ? record.url : '',
      commandLines: command,
      enabled: record.enabled !== false,
      timeoutSeconds,
      allowedTools: allowed,
      writeTools,
      readTools: Array.isArray(record.read_tools) ? record.read_tools.filter((v): v is string => typeof v === 'string').join(', ') : '',
      authHeaderEnv: typeof record.auth_header_env === 'string' ? record.auth_header_env : '',
      raw: { ...record },
    });
  }
  return { ok: true, drafts, error: null };
}

function serializeMcpServerDrafts(drafts: McpServerDraft[]): SerializeResult {
  const output: Record<string, unknown>[] = [];
  const seenNames = new Set<string>();
  for (const [index, draft] of drafts.entries()) {
    const prefix = `第 ${index + 1} 个 MCP Server：`;
    const name = draft.name.trim();
    if (!SERVER_NAME.test(name)) {
      return { text: null, error: `${prefix}name 仅允许字母、数字、_、-，长度 1-24` };
    }
    if (seenNames.has(name)) return { text: null, error: `${prefix}name 重复（${name}）` };
    seenNames.add(name);
    const timeoutSeconds = Number(draft.timeoutSeconds);
    if (!draft.timeoutSeconds.trim() || !Number.isFinite(timeoutSeconds) || timeoutSeconds < 0.5) {
      return { text: null, error: `${prefix}timeout_seconds 必须是 ≥ 0.5 的数字` };
    }
    const authHeaderEnv = draft.authHeaderEnv.trim();
    if (authHeaderEnv && !ENV_NAME.test(authHeaderEnv)) {
      return {
        text: null,
        error: `${prefix}auth_header_env 需为大写字母开头的环境变量名`,
      };
    }

    const base: Record<string, unknown> = { ...draft.raw };
    delete base.url;
    delete base.command;
    const transport = draft.transport;
    if (transport === 'http') {
      const url = draft.url.trim();
      if (!url) return { text: null, error: `${prefix}http 传输必须填写 url` };
      base.url = url;
    } else {
      const command = draft.commandLines
        .split(/\r?\n/)
        .map((part) => part.trim())
        .filter(Boolean);
      if (command.length === 0) {
        return { text: null, error: `${prefix}stdio 传输必须填写 command（每行一个参数）` };
      }
      base.command = command;
    }

    const server: Record<string, unknown> = {
      ...base,
      name,
      transport,
      enabled: draft.enabled,
      timeout_seconds: timeoutSeconds,
      allowed_tools: splitList(draft.allowedTools),
      write_tools: splitList(draft.writeTools),
      read_tools: splitList(draft.readTools),
    };
    if (authHeaderEnv) server.auth_header_env = authHeaderEnv;
    output.push(server);
  }
  return { text: JSON.stringify(output, null, 2), error: null };
}

/**
 * MCP Server 卡片编辑器。明文鉴权头只进入受控输入回调，由 Electron 主进程
 * 校验声明后加密写入 safeStorage；组件本身不持久化任何密钥。
 */
export default function McpServersEditor({
  value,
  onChange,
  authHeadersInput,
  onAuthHeaderChange,
  configuredHeaders,
}: McpServersEditorProps) {
  const initial = parseMcpServerDrafts(value);
  const [cards, setCards] = useState<McpServerDraft[]>(initial.drafts);
  const [rawDraft, setRawDraft] = useState(value);
  const [rawError, setRawError] = useState<string | null>(initial.error);
  const [cardError, setCardError] = useState<string | null>(null);
  const lastEmitted = useRef(value);

  useEffect(() => {
    if (value === lastEmitted.current) return;
    lastEmitted.current = value;
    setRawDraft(value);
    const parsed = parseMcpServerDrafts(value);
    if (parsed.ok) {
      setCards(parsed.drafts);
      setRawError(null);
      setCardError(null);
    } else {
      setRawError(parsed.error);
    }
  }, [value]);

  const emitCards = (next: McpServerDraft[]): void => {
    setCards(next);
    const result = serializeMcpServerDrafts(next);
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

  const updateCard = (index: number, patch: Partial<McpServerDraft>): void => {
    emitCards(cards.map((card, i) => (i === index ? { ...card, ...patch } : card)));
  };

  const handleRawChange = (next: string): void => {
    setRawDraft(next);
    lastEmitted.current = next;
    onChange(next);
    const parsed = parseMcpServerDrafts(next);
    if (parsed.ok) {
      setCards(parsed.drafts);
      setRawError(null);
      setCardError(null);
    } else {
      setRawError(parsed.error);
    }
  };

  const addServer = (): void => {
    const used = new Set(cards.map((card) => card.name.trim()));
    let suffix = cards.length + 1;
    while (used.has(`mcp-${suffix}`)) suffix += 1;
    emitCards([
      ...cards,
      {
        name: `mcp-${suffix}`,
        transport: 'http',
        url: '',
        commandLines: '',
        enabled: true,
        timeoutSeconds: '10',
        allowedTools: '',
        writeTools: '',
        readTools: '',
        authHeaderEnv: '',
        raw: {},
      },
    ]);
  };

  const removeServer = (index: number): void => {
    emitCards(cards.filter((_, i) => i !== index));
  };

  const error = rawError ?? cardError;

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <div className="text-xs font-medium text-slate-700">MCP Server（受控外部工具池）</div>
          <p className="mt-0.5 text-[11px] leading-relaxed text-slate-500">
            transport 支持 http 与 stdio；写入工具需在 write_tools 中明文声明，鉴权头只按
            auth_header_env 加密托管。
          </p>
        </div>
        <Button
          size="sm"
          variant="secondary"
          icon={<Icon name="plus" size={14} />}
          disabled={Boolean(rawError)}
          onClick={addServer}
        >
          新增 MCP Server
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
        <legend className="sr-only">MCP Server 列表</legend>
        {cards.length === 0 && (
          <div className="rounded-lg border border-dashed border-slate-200 bg-slate-50 px-3 py-4 text-center text-xs text-slate-500">
            暂未配置 MCP Server；启用受控 Tool-Calling Agent 后才会加载外部工具。
          </div>
        )}
        {cards.map((card, index) => {
          const envName = card.authHeaderEnv.trim();
          const envValid = ENV_NAME.test(envName);
          return (
            <section
              key={index}
              aria-label={`MCP Server ${card.name || index + 1}`}
              className="rounded-xl border border-slate-200 bg-slate-50/50 p-3.5"
            >
              <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-mono text-xs font-semibold text-slate-800">
                    {card.name || `未命名 MCP Server ${index + 1}`}
                  </span>
                  <Badge tone="info">{card.transport}</Badge>
                  {!card.enabled && <Badge tone="neutral">已停用</Badge>}
                </div>
                <button
                  type="button"
                  className="btn btn-ghost btn-sm text-rose-600"
                  aria-label={`删除 MCP Server ${card.name || index + 1}`}
                  onClick={() => removeServer(index)}
                >
                  <Icon name="trash" size={14} />
                  删除
                </button>
              </div>

              <div className="grid gap-3 md:grid-cols-2">
                <label className="block text-xs text-slate-600">
                  名称（name）
                  <input
                    className="input input-sm mt-1 font-mono"
                    maxLength={24}
                    value={card.name}
                    onChange={(event) => updateCard(index, { name: event.target.value })}
                  />
                </label>
                <div className="grid grid-cols-2 gap-3">
                  <label className="block text-xs text-slate-600">
                    传输（transport）
                    <select
                      className="input input-sm mt-1"
                      value={card.transport}
                      onChange={(event) =>
                        updateCard(index, {
                          transport: event.target.value === 'stdio' ? 'stdio' : 'http',
                        })
                      }
                    >
                      <option value="http">http</option>
                      <option value="stdio">stdio</option>
                    </select>
                  </label>
                  <label className="flex items-end gap-2 pb-1.5 text-xs text-slate-600">
                    <input
                      type="checkbox"
                      checked={card.enabled}
                      onChange={(event) => updateCard(index, { enabled: event.target.checked })}
                    />
                    <span>启用该 Server</span>
                  </label>
                </div>

                {card.transport === 'http' ? (
                  <label className="block text-xs text-slate-600 md:col-span-2">
                    HTTP URL（url）
                    <input
                      className="input input-sm mt-1"
                      placeholder="https://mcp.example.com/rpc"
                      value={card.url}
                      onChange={(event) => updateCard(index, { url: event.target.value })}
                    />
                  </label>
                ) : (
                  <label className="block text-xs text-slate-600 md:col-span-2">
                    stdio 命令数组（command，每行一个参数）
                    <textarea
                      rows={3}
                      className="input input-sm mt-1 font-mono"
                      placeholder={'npx\n-y\n@modelcontextprotocol/server-filesystem'}
                      value={card.commandLines}
                      onChange={(event) =>
                        updateCard(index, { commandLines: event.target.value })
                      }
                    />
                  </label>
                )}

                <label className="block text-xs text-slate-600">
                  超时（timeout_seconds，≥ 0.5）
                  <input
                    type="number"
                    min={0.5}
                    step={0.5}
                    className="input input-sm mt-1"
                    value={card.timeoutSeconds}
                    onChange={(event) =>
                      updateCard(index, { timeoutSeconds: event.target.value })
                    }
                  />
                </label>
                <label className="block text-xs text-slate-600">
                  鉴权头环境变量（auth_header_env，可选）
                  <input
                    className="input input-sm mt-1 font-mono"
                    placeholder="MCP_AUTH_TOKEN"
                    value={card.authHeaderEnv}
                    onChange={(event) =>
                      updateCard(index, { authHeaderEnv: event.target.value })
                    }
                  />
                </label>
                <label className="block text-xs text-slate-600">
                  可调用工具白名单（allowed_tools，逗号或换行分隔）
                  <textarea
                    rows={2}
                    className="input input-sm mt-1 font-mono"
                    placeholder="query_express, query_order"
                    value={card.allowedTools}
                    onChange={(event) => updateCard(index, { allowedTools: event.target.value })}
                  />
                </label>
                <label className="block text-xs text-slate-600">
                  写入工具（write_tools，逗号或换行分隔）
                  <textarea
                    rows={2}
                    className="input input-sm mt-1 font-mono"
                    placeholder="save_customer_note"
                    value={card.writeTools}
                    onChange={(event) => updateCard(index, { writeTools: event.target.value })}
                  />
                </label>
              </div>

              {envValid && (
                <label className="mt-3 block text-xs text-slate-600">
                  {envName} 鉴权头值（状态：
                  {configuredHeaders?.[envName] ? '已配置' : '未配置'}）
                  <input
                    type="password"
                    autoComplete="off"
                    className="input input-sm mt-1"
                    placeholder="留空表示不修改"
                    value={authHeadersInput[envName] ?? ''}
                    onChange={(event) => onAuthHeaderChange?.(envName, event.target.value)}
                  />
                </label>
              )}
              {envName && !envValid && (
                <p className="mt-2 text-[11px] text-amber-700">
                  填写合法的 auth_header_env（如 MCP_AUTH_TOKEN）后，可在此录入对应鉴权头。
                </p>
              )}
            </section>
          );
        })}
      </fieldset>

      <details className="rounded-lg border border-slate-200 bg-slate-50/70 p-3">
        <summary className="cursor-pointer text-xs font-medium text-slate-700">
          展开查看/编辑 MCP 原始 JSON（高级）
        </summary>
        <p className="mt-2 text-[11px] text-slate-500">
          原始 JSON 与卡片双向同步；高级 JSON 中不得写入鉴权头明文，只填写 auth_header_env
          名称。
        </p>
        <textarea
          aria-label="MCP Server 配置 JSON 数组"
          rows={6}
          spellCheck={false}
          className="input mt-2 font-mono text-xs"
          placeholder='[{"name":"filesystem","transport":"http","url":"https://..."}]'
          value={rawDraft}
          onChange={(event) => handleRawChange(event.target.value)}
        />
      </details>
    </div>
  );
}
