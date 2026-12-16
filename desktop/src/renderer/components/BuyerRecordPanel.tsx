import { useCallback, useEffect, useState } from 'react';
import type { BuyerRecordView, ChatMessageView } from '../../shared/api';
import { resolveMediaUrl } from '../api/client';
import { ApiError, toUserMessage } from '../api/errors';
import { getBuyerRecord } from '../api/learning';
import { toast } from '../stores/toastStore';
import { cn, formatTime } from '../utils/format';
import StateBadge from './StateBadge';

type RecordTab = 'messages' | 'items' | 'orders' | 'images';

interface PreviewImage {
  url: string;
  caption?: string;
  meta?: string;
}

interface BuyerRecordPanelProps {
  buyerId: string;
  onClose(): void;
}

const ROLE_LABELS: Record<string, string> = {
  buyer: '买家',
  agent: '客服(自动)',
  human: '客服(真人)',
};

const ORDER_KIND_LABELS: Record<string, string> = {
  customization: '定制订单',
  order_message: '订单消息',
  received: '确认收货',
};

function isSessionState(value: string | null): value is 'auto' | 'paused' | 'closed' {
  return value === 'auto' || value === 'paused' || value === 'closed';
}

function MessageRow({
  msg,
  onPreview,
}: {
  msg: ChatMessageView;
  onPreview(img: PreviewImage): void;
}) {
  const isHuman = msg.role === 'human';
  const isAgent = msg.role === 'agent';
  const rowClass = isHuman
    ? 'border border-amber-200 bg-amber-50 text-amber-950'
    : isAgent
      ? 'border border-sky-100 bg-sky-50 text-slate-800'
      : 'bg-slate-50 text-slate-800';

  return (
    <li className={`rounded-md px-3 py-2 text-xs ${rowClass}`}>
      <div className="mb-1 flex items-center justify-between gap-2 text-[11px] text-slate-500">
        <span className="font-medium text-slate-700">{ROLE_LABELS[msg.role] ?? msg.role}</span>
        <div className="flex items-center gap-2">
          {msg.item_id && (
            <span className="rounded bg-white/80 px-1.5 py-0.5 font-mono text-[10px] text-slate-600">
              商品 {msg.item_id}
            </span>
          )}
          {msg.ts && <span>{formatTime(msg.ts)}</span>}
        </div>
      </div>
      <div className="whitespace-pre-wrap break-words text-sm">{msg.text || '（无文字）'}</div>
      {msg.image_urls.length > 0 && (
        <div className="mt-2 flex flex-wrap gap-2">
          {msg.image_urls.map((url, idx) => {
            const resolved = resolveMediaUrl(url);
            return (
              <button
                key={`${url}-${idx}`}
                type="button"
                className="overflow-hidden rounded border border-slate-200 bg-white hover:opacity-90"
                onClick={() =>
                  onPreview({
                    url: resolved,
                    caption: msg.text,
                    meta: `${ROLE_LABELS[msg.role] ?? msg.role}${msg.ts ? ` · ${formatTime(msg.ts)}` : ''}`,
                  })
                }
              >
                <img
                  src={resolved}
                  alt={`聊天图片 ${idx + 1}`}
                  className="h-16 w-16 object-cover"
                />
              </button>
            );
          })}
        </div>
      )}
    </li>
  );
}

/**
 * 客户完整记录看板：展示聊天记录、关联商品、订单/定制与全部图片（支持点击大图预览）。
 */
export default function BuyerRecordPanel({ buyerId, onClose }: BuyerRecordPanelProps) {
  const [record, setRecord] = useState<BuyerRecordView | null>(null);
  const [loading, setLoading] = useState(true);
  const [tab, setTab] = useState<RecordTab>('messages');
  const [preview, setPreview] = useState<PreviewImage | null>(null);

  const load = useCallback(
    async (signal?: AbortSignal): Promise<void> => {
      setLoading(true);
      try {
        setRecord(await getBuyerRecord(buyerId, signal));
      } catch (error) {
        if (error instanceof ApiError && error.kind === 'aborted') return;
        toast.error(toUserMessage(error));
      } finally {
        if (!signal?.aborted) setLoading(false);
      }
    },
    [buyerId],
  );

  useEffect(() => {
    const controller = new AbortController();
    setRecord(null);
    void load(controller.signal);
    return () => controller.abort();
  }, [load]);

  const tabs: Array<{ id: RecordTab; label: string }> = [
    { id: 'messages', label: `聊天记录 (${record?.messages.length ?? 0})` },
    { id: 'items', label: `关联商品 (${record?.items.length ?? 0})` },
    { id: 'orders', label: `订单/定制 (${record?.orders.length ?? 0})` },
    { id: 'images', label: `全部图片 (${record?.images.length ?? 0})` },
  ];

  return (
    <div className="flex h-full flex-col rounded-lg border border-slate-200 bg-white">
      <div className="flex items-start justify-between gap-2 border-b border-slate-100 px-4 py-3">
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <h2 className="truncate text-sm font-semibold text-slate-900">
              {record?.profile.nick || buyerId}
            </h2>
            {record && isSessionState(record.session_state) && (
              <StateBadge state={record.session_state} />
            )}
          </div>
          <div className="mt-0.5 truncate font-mono text-xs text-slate-500">{buyerId}</div>
        </div>
        <div className="flex shrink-0 items-center gap-2">
          <button
            type="button"
            className="text-xs text-slate-500 hover:text-slate-900 disabled:opacity-50"
            disabled={loading}
            onClick={() => void load()}
          >
            {loading ? '加载中…' : '刷新'}
          </button>
          <button
            type="button"
            className="rounded border border-slate-200 px-2 py-0.5 text-xs text-slate-600 hover:bg-slate-50"
            onClick={onClose}
          >
            关闭
          </button>
        </div>
      </div>

      <div className="flex flex-wrap gap-1 border-b border-slate-100 px-3 pt-2" role="tablist">
        {tabs.map((item) => (
          <button
            key={item.id}
            type="button"
            role="tab"
            aria-selected={tab === item.id}
            className={cn(
              'border-b-2 px-2.5 py-1.5 text-xs',
              tab === item.id
                ? 'border-slate-900 font-medium text-slate-900'
                : 'border-transparent text-slate-500 hover:text-slate-800',
            )}
            onClick={() => setTab(item.id)}
          >
            {item.label}
          </button>
        ))}
      </div>

      <div className="min-h-0 flex-1 overflow-auto p-3">
        {loading && !record ? (
          <p className="py-6 text-center text-xs text-slate-400">正在加载客户完整记录…</p>
        ) : !record ? (
          <p className="py-6 text-center text-xs text-slate-400">暂无记录</p>
        ) : tab === 'messages' ? (
          record.messages.length === 0 ? (
            <p className="py-6 text-center text-xs text-slate-400">暂无聊天记录</p>
          ) : (
            <ul className="space-y-2">
              {record.messages.map((msg, idx) => (
                <MessageRow key={`${msg.msg_id ?? idx}-${idx}`} msg={msg} onPreview={setPreview} />
              ))}
            </ul>
          )
        ) : tab === 'items' ? (
          record.items.length === 0 ? (
            <p className="py-6 text-center text-xs text-slate-400">暂未关联到具体商品</p>
          ) : (
            <ul className="space-y-2">
              {record.items.map((item) => (
                <li
                  key={item.item_id}
                  className="flex items-center gap-3 rounded-md border border-slate-200 p-2.5"
                >
                  {item.image_url ? (
                    <button
                      type="button"
                      className="shrink-0 overflow-hidden rounded border border-slate-200"
                      onClick={() =>
                        setPreview({
                          url: resolveMediaUrl(item.image_url ?? ''),
                          caption: item.title || item.item_id,
                          meta: item.price ? `价格：${item.price}` : undefined,
                        })
                      }
                    >
                      <img
                        src={resolveMediaUrl(item.image_url)}
                        alt={item.title || item.item_id}
                        className="h-14 w-14 object-cover"
                      />
                    </button>
                  ) : (
                    <div className="flex h-14 w-14 shrink-0 items-center justify-center rounded bg-slate-100 text-[11px] text-slate-400">
                      无图
                    </div>
                  )}
                  <div className="min-w-0 flex-1">
                    <div className="truncate text-sm font-medium text-slate-900">
                      {item.title || `商品 ${item.item_id}`}
                    </div>
                    <div className="mt-0.5 font-mono text-xs text-slate-500">{item.item_id}</div>
                    <div className="mt-1 flex items-center gap-2 text-xs text-slate-600">
                      {item.price && <span className="font-medium text-rose-600">{item.price}</span>}
                      {item.has_notes && (
                        <span className="rounded bg-emerald-50 px-1.5 py-0.5 text-[11px] text-emerald-700">
                          已录资料
                        </span>
                      )}
                    </div>
                  </div>
                </li>
              ))}
            </ul>
          )
        ) : tab === 'orders' ? (
          <div className="space-y-2">
            <p className="rounded bg-slate-50 px-2.5 py-1.5 text-[11px] text-slate-500">
              记录来源于闲鱼消息线索与人工收货标记，非闲鱼官方订单接口数据。
            </p>
            {record.orders.length === 0 ? (
              <p className="py-6 text-center text-xs text-slate-400">暂无订单或定制记录</p>
            ) : (
              <ul className="space-y-2">
                {record.orders.map((order) => (
                  <li
                    key={order.order_id}
                    className="rounded-md border border-slate-200 p-2.5 text-xs"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="rounded bg-indigo-50 px-1.5 py-0.5 font-medium text-indigo-700">
                        {ORDER_KIND_LABELS[order.kind] ?? order.kind}
                      </span>
                      <span className="text-slate-400">
                        {order.ts ? formatTime(order.ts) : '—'}
                      </span>
                    </div>
                    <p className="mt-1.5 text-sm text-slate-800">{order.summary || '—'}</p>
                    {order.item_id && (
                      <div className="mt-1 font-mono text-[11px] text-slate-500">
                        商品：{order.item_id}
                      </div>
                    )}
                    {order.image_urls.length > 0 && (
                      <div className="mt-2 flex flex-wrap gap-2">
                        {order.image_urls.map((url, idx) => {
                          const resolved = resolveMediaUrl(url);
                          return (
                            <button
                              key={`${url}-${idx}`}
                              type="button"
                              className="overflow-hidden rounded border border-slate-200"
                              onClick={() =>
                                setPreview({
                                  url: resolved,
                                  caption: order.summary,
                                  meta: order.ts ? formatTime(order.ts) : undefined,
                                })
                              }
                            >
                              <img
                                src={resolved}
                                alt={`订单图片 ${idx + 1}`}
                                className="h-14 w-14 object-cover"
                              />
                            </button>
                          );
                        })}
                      </div>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </div>
        ) : record.images.length === 0 ? (
          <p className="py-6 text-center text-xs text-slate-400">暂无图片记录</p>
        ) : (
          <div className="grid grid-cols-3 gap-2">
            {record.images.map((img) => {
              const resolved = resolveMediaUrl(img.url);
              return (
                <button
                  key={img.media_id}
                  type="button"
                  className="group relative overflow-hidden rounded-md border border-slate-200 bg-slate-50 text-left"
                  onClick={() =>
                    setPreview({
                      url: resolved,
                      caption: img.caption,
                      meta: `${ROLE_LABELS[img.role] ?? img.role}${img.ts ? ` · ${formatTime(img.ts)}` : ''}`,
                    })
                  }
                >
                  <img
                    src={resolved}
                    alt={img.caption || '往来图片'}
                    className="h-24 w-full object-cover transition group-hover:scale-105"
                  />
                  <div className="truncate bg-white/90 px-1.5 py-0.5 text-[10px] text-slate-600">
                    {ROLE_LABELS[img.role] ?? img.role}
                  </div>
                </button>
              );
            })}
          </div>
        )}
      </div>

      {preview && (
        <div
          role="dialog"
          aria-label="图片预览"
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-6"
          onClick={() => setPreview(null)}
        >
          <div
            className="max-h-full max-w-2xl overflow-hidden rounded-lg bg-white p-3 shadow-xl"
            onClick={(e) => e.stopPropagation()}
          >
            <img
              src={preview.url}
              alt={preview.caption || '大图预览'}
              className="max-h-[70vh] max-w-full rounded object-contain"
            />
            {(preview.caption || preview.meta) && (
              <div className="mt-2 space-y-0.5 text-xs text-slate-600">
                {preview.meta && <div className="text-slate-400">{preview.meta}</div>}
                {preview.caption && <div className="text-slate-800">{preview.caption}</div>}
              </div>
            )}
            <div className="mt-3 flex justify-end">
              <button
                type="button"
                className="rounded bg-slate-900 px-3 py-1 text-xs text-white hover:bg-slate-700"
                onClick={() => setPreview(null)}
              >
                关闭预览
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
