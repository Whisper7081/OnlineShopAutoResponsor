import { useCallback, useEffect, useState, type FormEvent } from 'react';
import type { HealthResponse } from '../../shared/api';
import { simulateInbound } from '../api/adapters';
import { toUserMessage } from '../api/errors';
import { getHealth } from '../api/rules';
import { toast } from '../stores/toastStore';
import Badge, { type BadgeTone } from './ui/Badge';
import Button from './ui/Button';
import Card from './ui/Card';
import Icon from './ui/Icon';

interface DebugRound {
  msgId: string;
  ts: string;
  buyerId: string;
  buyerNick: string;
  buyerText: string;
  imageUrls: string[];
  reply: string | null;
  status: string;
  reason: string | null;
}

interface AgentDebugSandboxProps {
  /** 收到 Agent 回复后通知父级刷新 Trace */
  onReplied?: () => void;
}

function statusTone(status: string): BadgeTone {
  if (status === 'replied' || status === 'customization_forwarded') return 'success';
  if (status === 'escalated' || status === 'rate_limited') return 'warning';
  return 'neutral';
}

function splitImageUrls(raw: string): string[] {
  return raw
    .split(/\r?\n/)
    .map((item) => item.trim())
    .filter(Boolean);
}

/**
 * 在线调试沙盒：只在 `/healthz` 确认真实闲鱼通道为 mock 时开放，
 * 防止误把调试消息发给真实买家。每次请求使用独立的 `sim-<timestamp>` msg_id。
 */
export default function AgentDebugSandbox({ onReplied }: AgentDebugSandboxProps) {
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [healthLoading, setHealthLoading] = useState(true);
  const [healthError, setHealthError] = useState<string | null>(null);
  const [buyerId, setBuyerId] = useState('debug_buyer_1');
  const [buyerNick, setBuyerNick] = useState('');
  const [itemId, setItemId] = useState('');
  const [text, setText] = useState('');
  const [imageUrlsText, setImageUrlsText] = useState('');
  const [rounds, setRounds] = useState<DebugRound[]>([]);
  const [sending, setSending] = useState(false);

  const loadHealth = useCallback(async (signal?: AbortSignal): Promise<void> => {
    setHealthLoading(true);
    setHealthError(null);
    try {
      setHealth(await getHealth(signal));
    } catch (error) {
      if (signal?.aborted) return;
      setHealth(null);
      setHealthError(toUserMessage(error));
    } finally {
      if (!signal?.aborted) setHealthLoading(false);
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void loadHealth(controller.signal);
    return () => controller.abort();
  }, [loadHealth]);

  const isMock = health?.xianyu_backend === 'mock';
  const sendBlocked = healthLoading || !isMock;

  const handleSubmit = async (event: FormEvent<HTMLFormElement>): Promise<void> => {
    event.preventDefault();
    if (!isMock || sending) return;
    const cleanBuyerId = buyerId.trim();
    const cleanText = text.trim();
    const imageUrls = splitImageUrls(imageUrlsText);
    if (!cleanBuyerId) {
      toast.error('买家 ID 不能为空');
      return;
    }
    if (!cleanText && imageUrls.length === 0) {
      toast.error('请填写消息内容或至少一个图片 URL');
      return;
    }

    const msgId = `sim-${Date.now()}`;
    const cleanNick = buyerNick.trim();
    const cleanItemId = itemId.trim();
    const ts = new Date().toISOString();
    setSending(true);
    try {
      const response = await simulateInbound({
        msg_id: msgId,
        buyer_id: cleanBuyerId,
        ...(cleanNick ? { buyer_nick: cleanNick } : {}),
        text: cleanText,
        ...(cleanItemId ? { item_id: cleanItemId } : {}),
        ...(imageUrls.length > 0 ? { image_urls: imageUrls } : {}),
      });
      setRounds((prev) => [
        ...prev,
        {
          msgId,
          ts,
          buyerId: cleanBuyerId,
          buyerNick: cleanNick,
          buyerText: cleanText,
          imageUrls,
          reply: response.reply,
          status: response.status,
          reason: response.reason,
        },
      ]);
      setText('');
      setImageUrlsText('');
      onReplied?.();
    } catch (error) {
      toast.error(toUserMessage(error));
    } finally {
      setSending(false);
    }
  };

  return (
    <Card
      title="在线调试沙盒"
      description="通过现有 /api/simulate/inbound 走完整客服 Agent 链路；不会访问真实闲鱼买家。"
      actions={
        <Button
          size="sm"
          variant="ghost"
          icon={<Icon name="refresh" size={14} />}
          loading={healthLoading}
          onClick={() => void loadHealth()}
        >
          刷新通道状态
        </Button>
      }
    >
      <div className="space-y-4">
        {health && !isMock && (
          <div
            role="alert"
            className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2.5 text-xs leading-relaxed text-rose-800"
          >
            当前闲鱼通道为真实模式（{health.xianyu_backend}
            ），为防止误发真实买家消息，在线模拟仅在 mock 通道下可用。
          </div>
        )}
        {!healthLoading && healthError && (
          <div
            role="alert"
            className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2.5 text-xs text-rose-800"
          >
            无法确认闲鱼通道状态，在线模拟已禁用：{healthError}
          </div>
        )}
        {healthLoading && !health && (
          <div className="text-xs text-slate-500">正在确认闲鱼通道…</div>
        )}
        {health && isMock && (
          <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-800">
            当前为 mock 调试通道，可安全发送模拟消息。
          </div>
        )}

        <form className="space-y-3" onSubmit={(event) => void handleSubmit(event)}>
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="block text-xs text-slate-600">
              买家 ID（buyer_id）
              <input
                className="input input-sm mt-1 font-mono"
                value={buyerId}
                onChange={(event) => setBuyerId(event.target.value)}
              />
            </label>
            <label className="block text-xs text-slate-600">
              买家昵称（buyer_nick，可选）
              <input
                className="input input-sm mt-1"
                placeholder="调试买家"
                value={buyerNick}
                onChange={(event) => setBuyerNick(event.target.value)}
              />
            </label>
          </div>
          <label className="block text-xs text-slate-600">
            商品 ID（item_id，可选）
            <input
              className="input input-sm mt-1 font-mono"
              placeholder="不填则不附带商品线索"
              value={itemId}
              onChange={(event) => setItemId(event.target.value)}
            />
          </label>
          <label className="block text-xs text-slate-600">
            消息内容（msg_id 自动生成：sim-&lt;timestamp&gt;）
            <textarea
              rows={3}
              className="input mt-1"
              placeholder="例如：这款有现货吗？"
              value={text}
              onChange={(event) => setText(event.target.value)}
            />
          </label>
          <label className="block text-xs text-slate-600">
            图片 URL（可选，每行一个；仅 mock 联调）
            <textarea
              rows={2}
              className="input input-sm mt-1 font-mono"
              placeholder="https://example.com/image.jpg"
              value={imageUrlsText}
              onChange={(event) => setImageUrlsText(event.target.value)}
            />
          </label>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="text-[11px] text-slate-400">
              收到回复后会自动刷新右侧 Trace 列表。
            </span>
            <Button
              type="submit"
              variant="primary"
              size="sm"
              loading={sending}
              disabled={sendBlocked}
              icon={<Icon name="play" size={14} />}
            >
              {sending ? '发送中…' : '发送模拟消息'}
            </Button>
          </div>
        </form>

        <div className="border-t border-slate-100 pt-3">
          <div className="mb-2 flex items-center justify-between gap-2">
            <h3 className="text-xs font-semibold text-slate-700">对话流</h3>
            {rounds.length > 0 && (
              <button
                type="button"
                className="text-[11px] text-slate-400 hover:text-slate-600"
                onClick={() => setRounds([])}
              >
                清空对话
              </button>
            )}
          </div>
          {rounds.length === 0 ? (
            <div className="rounded-lg border border-dashed border-slate-200 bg-slate-50 px-3 py-5 text-center text-xs text-slate-500">
              暂无调试消息。发送一条 mock 入站消息后，会在这里看到买家消息、Agent
              回复与本轮 status / reason。
            </div>
          ) : (
            <div className="max-h-[42vh] space-y-4 overflow-y-auto pr-1">
              {rounds.map((round) => (
                <div key={round.msgId} className="space-y-1.5">
                  <div className="flex justify-start">
                    <div className="max-w-[90%] rounded-xl rounded-tl-sm border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-800">
                      <div className="mb-0.5 flex flex-wrap items-center gap-1.5 text-[10px] text-slate-400">
                        <span>买家</span>
                        <span className="font-mono">{round.buyerId}</span>
                        {round.buyerNick && <span>{round.buyerNick}</span>}
                      </div>
                      {round.buyerText && (
                        <div className="whitespace-pre-wrap break-words">{round.buyerText}</div>
                      )}
                      {round.imageUrls.map((url) => (
                        <div key={url} className="mt-1 break-all font-mono text-[10px] text-slate-500">
                          [图片] {url}
                        </div>
                      ))}
                    </div>
                  </div>
                  <div className="flex justify-end">
                    <div className="max-w-[90%] rounded-xl rounded-tr-sm border border-sky-100 bg-sky-50 px-3 py-2 text-xs text-slate-800">
                      <div className="mb-1 flex flex-wrap items-center gap-1.5 text-[10px] text-slate-400">
                        <span>Agent</span>
                        <span className="font-mono">{round.msgId}</span>
                      </div>
                      <div className="whitespace-pre-wrap break-words">
                        {round.reply ?? '未生成回复'}
                      </div>
                      <div className="mt-1.5 flex flex-wrap gap-1.5">
                        <Badge tone={statusTone(round.status)}>{round.status}</Badge>
                        <Badge tone="neutral">reason: {round.reason || '无'}</Badge>
                      </div>
                    </div>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </Card>
  );
}
