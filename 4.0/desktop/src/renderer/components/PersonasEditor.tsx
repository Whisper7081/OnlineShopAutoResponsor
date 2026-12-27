import { useEffect, useRef, useState } from 'react';
import Button from './ui/Button';
import Icon from './ui/Icon';

interface PersonaDraft {
  personaId: string;
  name: string;
  umoPrefixes: string;
  promptAppendix: string;
  raw: Record<string, unknown>;
}

interface ParseResult {
  ok: boolean;
  drafts: PersonaDraft[];
  error: string | null;
}

interface SerializeResult {
  text: string | null;
  error: string | null;
}

interface PersonasEditorProps {
  /** config.agentPersonasJson 的受控值 */
  value: string;
  onChange: (value: string) => void;
}

function splitPrefixes(raw: string): string[] {
  return [...new Set(raw.split(/[\n,，]+/).map((item) => item.trim()).filter(Boolean))];
}

function parsePersonaDrafts(raw: string): ParseResult {
  if (!raw.trim()) return { ok: true, drafts: [], error: null };
  let parsed: unknown;
  try {
    parsed = JSON.parse(raw);
  } catch {
    return { ok: false, drafts: [], error: '场景人设原始 JSON 不是合法 JSON' };
  }
  if (!Array.isArray(parsed)) {
    return { ok: false, drafts: [], error: '场景人设配置必须是 JSON 数组' };
  }
  const drafts: PersonaDraft[] = [];
  for (const [index, item] of parsed.entries()) {
    if (typeof item !== 'object' || item === null || Array.isArray(item)) {
      return { ok: false, drafts: [], error: `第 ${index + 1} 个场景人设必须是 JSON 对象` };
    }
    const record = item as Record<string, unknown>;
    const rawPrefixes = record.umo_prefixes;
    if (
      rawPrefixes !== undefined &&
      (!Array.isArray(rawPrefixes) || !rawPrefixes.every((prefix) => typeof prefix === 'string'))
    ) {
      return {
        ok: false,
        drafts: [],
        error: `第 ${index + 1} 个场景人设的 umo_prefixes 必须是字符串数组`,
      };
    }
    drafts.push({
      personaId: typeof record.persona_id === 'string' ? record.persona_id : '',
      name: typeof record.name === 'string' ? record.name : '',
      umoPrefixes: Array.isArray(rawPrefixes) ? rawPrefixes.join('\n') : '',
      promptAppendix: typeof record.prompt_appendix === 'string' ? record.prompt_appendix : '',
      raw: { ...record },
    });
  }
  return { ok: true, drafts, error: null };
}

function serializePersonaDrafts(drafts: PersonaDraft[]): SerializeResult {
  const output: Record<string, unknown>[] = [];
  const seenIds = new Set<string>();
  for (const [index, draft] of drafts.entries()) {
    const prefix = `第 ${index + 1} 个场景人设：`;
    const personaId = draft.personaId.trim();
    const name = draft.name.trim();
    if (!personaId) return { text: null, error: `${prefix}persona_id 不能为空` };
    if (seenIds.has(personaId)) {
      return { text: null, error: `${prefix}persona_id 重复（${personaId}）` };
    }
    seenIds.add(personaId);
    if (!name) return { text: null, error: `${prefix}name 不能为空` };
    output.push({
      ...draft.raw,
      persona_id: personaId,
      name,
      umo_prefixes: splitPrefixes(draft.umoPrefixes),
      prompt_appendix: draft.promptAppendix.trim(),
    });
  }
  return { text: JSON.stringify(output, null, 2), error: null };
}

/**
 * 场景人设可视化编辑器。人设只追加到 reply-rules.md 底座之后，
 * 公共护栏与 guard.py 后置检查仍然强制生效。
 */
export default function PersonasEditor({ value, onChange }: PersonasEditorProps) {
  const initial = parsePersonaDrafts(value);
  const [cards, setCards] = useState<PersonaDraft[]>(initial.drafts);
  const [rawDraft, setRawDraft] = useState(value);
  const [rawError, setRawError] = useState<string | null>(initial.error);
  const [cardError, setCardError] = useState<string | null>(null);
  const lastEmitted = useRef(value);

  useEffect(() => {
    if (value === lastEmitted.current) return;
    lastEmitted.current = value;
    setRawDraft(value);
    const parsed = parsePersonaDrafts(value);
    if (parsed.ok) {
      setCards(parsed.drafts);
      setRawError(null);
      setCardError(null);
    } else {
      setRawError(parsed.error);
    }
  }, [value]);

  const emitCards = (next: PersonaDraft[]): void => {
    setCards(next);
    const result = serializePersonaDrafts(next);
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

  const updateCard = (index: number, patch: Partial<PersonaDraft>): void => {
    emitCards(cards.map((card, i) => (i === index ? { ...card, ...patch } : card)));
  };

  const handleRawChange = (next: string): void => {
    setRawDraft(next);
    lastEmitted.current = next;
    onChange(next);
    const parsed = parsePersonaDrafts(next);
    if (parsed.ok) {
      setCards(parsed.drafts);
      setRawError(null);
      setCardError(null);
    } else {
      setRawError(parsed.error);
    }
  };

  const addPersona = (): void => {
    const used = new Set(cards.map((card) => card.personaId.trim()));
    let suffix = cards.length + 1;
    while (used.has(`persona-${suffix}`)) suffix += 1;
    emitCards([
      ...cards,
      {
        personaId: `persona-${suffix}`,
        name: '',
        umoPrefixes: '',
        promptAppendix: '',
        raw: {},
      },
    ]);
  };

  const removePersona = (index: number): void => {
    emitCards(cards.filter((_, i) => i !== index));
  };

  const error = rawError ?? cardError;

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <div className="text-xs font-medium text-slate-700">场景人设（Persona）</div>
          <p className="mt-1 rounded-md border border-amber-200 bg-amber-50 px-2.5 py-1.5 text-[11px] leading-relaxed text-amber-800">
            所有场景人设仅作为附加段叠加在 <code>reply-rules.md</code>{' '}
            之后，不绕过护栏。
          </p>
        </div>
        <Button
          size="sm"
          variant="secondary"
          icon={<Icon name="plus" size={14} />}
          disabled={Boolean(rawError)}
          onClick={addPersona}
        >
          新增场景人设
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
        <legend className="sr-only">场景人设列表</legend>
        {cards.length === 0 && (
          <div className="rounded-lg border border-dashed border-slate-200 bg-slate-50 px-3 py-4 text-center text-xs text-slate-500">
            暂无自定义场景人设，后端将使用内置默认人设。
          </div>
        )}
        {cards.map((card, index) => (
          <section
            key={index}
            aria-label={`场景人设 ${card.name || card.personaId || index + 1}`}
            className="rounded-xl border border-slate-200 bg-slate-50/50 p-3.5"
          >
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <div>
                <div className="text-xs font-semibold text-slate-800">
                  {card.name || `未命名场景人设 ${index + 1}`}
                </div>
                {card.personaId && (
                  <div className="mt-0.5 font-mono text-[11px] text-slate-400">
                    {card.personaId}
                  </div>
                )}
              </div>
              <button
                type="button"
                className="btn btn-ghost btn-sm text-rose-600"
                aria-label={`删除场景人设 ${card.name || card.personaId || index + 1}`}
                onClick={() => removePersona(index)}
              >
                <Icon name="trash" size={14} />
                删除
              </button>
            </div>

            <div className="grid gap-3 md:grid-cols-2">
              <label className="block text-xs text-slate-600">
                人设 ID（persona_id，唯一标识）
                <input
                  className="input input-sm mt-1 font-mono"
                  value={card.personaId}
                  onChange={(event) => updateCard(index, { personaId: event.target.value })}
                />
              </label>
              <label className="block text-xs text-slate-600">
                显示名称（name）
                <input
                  className="input input-sm mt-1"
                  value={card.name}
                  onChange={(event) => updateCard(index, { name: event.target.value })}
                />
              </label>
              <label className="block text-xs text-slate-600 md:col-span-2">
                UMO 前缀（umo_prefixes，逗号或换行分隔；留空表示默认兜底）
                <textarea
                  rows={2}
                  className="input input-sm mt-1 font-mono"
                  placeholder={'xianyu_default:buyer:\nqq_default:group:'}
                  value={card.umoPrefixes}
                  onChange={(event) => updateCard(index, { umoPrefixes: event.target.value })}
                />
              </label>
              <label className="block text-xs text-slate-600 md:col-span-2">
                附加人设文本（prompt_appendix）
                <textarea
                  rows={4}
                  className="input input-sm mt-1"
                  placeholder="仅追加在该场景的规则底座之后，不得覆盖安全红线。"
                  value={card.promptAppendix}
                  onChange={(event) =>
                    updateCard(index, { promptAppendix: event.target.value })
                  }
                />
              </label>
            </div>
          </section>
        ))}
      </fieldset>

      <details className="rounded-lg border border-slate-200 bg-slate-50/70 p-3">
        <summary className="cursor-pointer text-xs font-medium text-slate-700">
          展开查看/编辑人设原始 JSON（高级）
        </summary>
        <textarea
          aria-label="场景人设原始 JSON"
          rows={6}
          spellCheck={false}
          className="input mt-2 font-mono text-xs"
          placeholder='[{"persona_id":"wholesale","name":"批发顾问"}]'
          value={rawDraft}
          onChange={(event) => handleRawChange(event.target.value)}
        />
      </details>
    </div>
  );
}
