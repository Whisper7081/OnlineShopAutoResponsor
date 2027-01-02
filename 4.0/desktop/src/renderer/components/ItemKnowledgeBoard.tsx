import { useCallback, useEffect, useState, type ChangeEvent, type FormEvent } from 'react';
import type { ItemImageView, ItemKnowledgeDetail, ItemKnowledgeSummary } from '../../shared/api';
import { ApiError, syncErrorMessage, toUserMessage } from '../api/errors';
import {
  deleteItemImage,
  getItemKnowledge,
  itemImageUrl,
  listItemKnowledge,
  saveItemKnowledge,
  syncItemSnapshot,
  syncSellerItems,
  uploadItemImage,
} from '../api/rules';
import { toast } from '../stores/toastStore';
import { cn } from '../utils/format';
import ConfirmDialog from './ConfirmDialog';

type PendingAction = { kind: 'save' } | { kind: 'delete-image'; image: ItemImageView } | null;

function readFileAsBase64(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      if (typeof reader.result === 'string') resolve(reader.result);
      else reject(new Error('无法读取图片文件'));
    };
    reader.onerror = () => reject(new Error('读取图片文件失败'));
    reader.readAsDataURL(file);
  });
}

/**
 * 商品资料看板（闲鱼抓取商品 + 补充文字 + 别名关键词 + 图片与发送说明）。
 * Agent 识别到对应 item_id 时会自动调取文字资料，并按图片发送说明触发发图端口。
 */
export default function ItemKnowledgeBoard() {
  const [items, setItems] = useState<ItemKnowledgeSummary[]>([]);
  const [loadingList, setLoadingList] = useState(true);
  const [newItemId, setNewItemId] = useState('');
  const [syncingAll, setSyncingAll] = useState(false);
  const [syncingNew, setSyncingNew] = useState(false);

  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [detail, setDetail] = useState<ItemKnowledgeDetail | null>(null);
  const [loadingDetail, setLoadingDetail] = useState(false);

  // 编辑态字段
  const [titleInput, setTitleInput] = useState('');
  const [aliasesInput, setAliasesInput] = useState('');
  const [notesInput, setNotesInput] = useState('');

  // 图片上传表单
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [sendNoteInput, setSendNoteInput] = useState('');
  const [publicUrlInput, setPublicUrlInput] = useState('');
  const [uploadingImage, setUploadingImage] = useState(false);

  const [pending, setPending] = useState<PendingAction>(null);
  const [submitting, setSubmitting] = useState(false);

  const loadList = useCallback(async (signal?: AbortSignal): Promise<void> => {
    setLoadingList(true);
    try {
      const res = await listItemKnowledge(signal);
      setItems(res.items);
    } catch (error) {
      if (error instanceof ApiError && error.kind === 'aborted') return;
      toast.error(toUserMessage(error));
    } finally {
      if (!signal?.aborted) setLoadingList(false);
    }
  }, []);

  const loadDetail = useCallback(async (itemId: string, signal?: AbortSignal): Promise<void> => {
    setLoadingDetail(true);
    try {
      const res = await getItemKnowledge(itemId, signal);
      setDetail(res);
      setTitleInput(res.title);
      setAliasesInput(res.aliases.join(', '));
      setNotesInput(res.notes);
    } catch (error) {
      if (error instanceof ApiError && error.kind === 'aborted') return;
      toast.error(toUserMessage(error));
    } finally {
      if (!signal?.aborted) setLoadingDetail(false);
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void loadList(controller.signal);
    return () => controller.abort();
  }, [loadList]);

  useEffect(() => {
    if (!selectedId) {
      setDetail(null);
      return;
    }
    const controller = new AbortController();
    void loadDetail(selectedId, controller.signal);
    return () => controller.abort();
  }, [selectedId, loadDetail]);

  const handleSyncAll = async () => {
    setSyncingAll(true);
    try {
      const result = await syncSellerItems();
      if (result.failed)
        toast.info(`已同步 ${result.count} 件，${result.failed} 件商品未同步，可重试`);
      else toast.success(`已同步 ${result.count} 件在售商品`);
    } catch (error) {
      toast.error(syncErrorMessage(error));
    } finally {
      await loadList();
      if (selectedId) {
        try {
          const fresh = await getItemKnowledge(selectedId);
          // 只更新当前快照，保留编辑框里未保存的文字。
          setDetail((previous) => (previous?.item_id === fresh.item_id ? fresh : previous));
        } catch (error) {
          toast.error(toUserMessage(error));
        }
      }
      setSyncingAll(false);
    }
  };

  const handleSyncItem = async (targetId: string): Promise<void> => {
    const id = targetId.trim();
    if (!id) {
      toast.error('请输入商品 ID');
      return;
    }
    setSyncingNew(true);
    try {
      const synced = await syncItemSnapshot(id);
      setNewItemId('');
      setSelectedId(synced.item_id);
      setDetail(synced);
      setTitleInput(synced.title);
      setAliasesInput(synced.aliases.join(', '));
      setNotesInput(synced.notes);
      toast.success(`已从闲鱼同步商品 ${synced.item_id}`);
      await loadList();
    } catch (error) {
      toast.error(toUserMessage(error));
    } finally {
      setSyncingNew(false);
    }
  };

  const handleCreateManual = async (): Promise<void> => {
    const id = newItemId.trim();
    if (!id) {
      toast.error('请先输入商品 ID');
      return;
    }
    setSyncingNew(true);
    try {
      const created = await saveItemKnowledge(id, { notes: '', aliases: [] });
      setNewItemId('');
      setSelectedId(created.item_id);
      setDetail(created);
      setTitleInput(created.title);
      setAliasesInput(created.aliases.join(', '));
      setNotesInput(created.notes);
      toast.success(`已登记本地商品 ${created.item_id}`);
      await loadList();
    } catch (error) {
      toast.error(toUserMessage(error));
    } finally {
      setSyncingNew(false);
    }
  };

  const handleFileChange = (event: ChangeEvent<HTMLInputElement>): void => {
    const file = event.target.files?.[0] ?? null;
    setSelectedFile(file);
  };

  const handleUploadImage = async (event: FormEvent<HTMLFormElement>): Promise<void> => {
    event.preventDefault();
    if (!selectedId) return;
    if (!selectedFile) {
      toast.error('请先选择要上传的图片文件');
      return;
    }
    if (!sendNoteInput.trim()) {
      toast.error('请填写图片发送说明（告诉 Agent 什么时候发送这张图）');
      return;
    }
    setUploadingImage(true);
    try {
      const base64 = await readFileAsBase64(selectedFile);
      await uploadItemImage(selectedId, {
        content_base64: base64,
        mime_type: selectedFile.type || 'image/png',
        send_note: sendNoteInput.trim(),
        public_url: publicUrlInput.trim() || undefined,
      });
      setSelectedFile(null);
      setSendNoteInput('');
      setPublicUrlInput('');
      toast.success('商品图片与发送说明已保存');
      await Promise.all([loadDetail(selectedId), loadList()]);
    } catch (error) {
      toast.error(toUserMessage(error));
    } finally {
      setUploadingImage(false);
    }
  };

  const confirmAction = async (): Promise<void> => {
    if (!pending || !selectedId) return;
    setSubmitting(true);
    try {
      if (pending.kind === 'save') {
        const aliases = aliasesInput
          .split(/[,，\n]/)
          .map((s) => s.trim())
          .filter(Boolean);
        const saved = await saveItemKnowledge(selectedId, {
          title: titleInput.trim() || undefined,
          notes: notesInput,
          aliases,
        });
        setDetail(saved);
        toast.success('商品资料已保存，Agent 下次回复自动生效');
        await loadList();
      } else {
        await deleteItemImage(selectedId, pending.image.image_id);
        toast.success('已删除该商品图片');
        await Promise.all([loadDetail(selectedId), loadList()]);
      }
    } catch (error) {
      toast.error(toUserMessage(error));
    } finally {
      setSubmitting(false);
      setPending(null);
    }
  };

  return (
    <section className="card p-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-sm font-semibold text-slate-800">
            闲鱼商品资料看板（文字 + 图片发送说明）
          </h2>
          <p className="mt-0.5 text-xs text-slate-500">
            闲鱼抓到的商品会自动出现在左侧；录入补充文字与图片发送说明后，Agent
            识别到对应商品会自动调取并在命中说明时触发发图。
          </p>
        </div>
        <button
          type="button"
          className="btn btn-primary btn-sm"
          disabled={syncingAll}
          onClick={() => void handleSyncAll()}
        >
          {syncingAll ? '正在同步在售商品…' : '一键同步闲鱼在售商品'}
        </button>
        <button
          type="button"
          className="btn btn-secondary btn-sm"
          disabled={loadingList}
          onClick={() => void loadList()}
        >
          {loadingList ? '刷新中…' : '刷新商品列表'}
        </button>
      </div>

      <div className="mt-3 flex flex-wrap gap-2">
        <label className="sr-only" htmlFor="kb-new-item-id">
          新增或同步商品 ID
        </label>
        <input
          id="kb-new-item-id"
          className="input min-w-[200px] flex-1"
          placeholder="输入闲鱼商品 ID（可从通道同步或手动登记）"
          value={newItemId}
          maxLength={100}
          onChange={(e) => setNewItemId(e.target.value)}
        />
        <button
          type="button"
          className="btn btn-primary btn-sm"
          disabled={syncingNew}
          onClick={() => void handleSyncItem(newItemId)}
        >
          {syncingNew ? '处理中…' : '从闲鱼拉取'}
        </button>
        <button
          type="button"
          className="btn btn-secondary btn-sm"
          disabled={syncingNew}
          onClick={() => void handleCreateManual()}
        >
          手动登记
        </button>
      </div>

      <div className="mt-4 grid gap-4 md:grid-cols-3">
        <div className="max-h-[540px] overflow-auto rounded-lg border border-slate-100 bg-slate-50/60 p-2">
          {items.map((item) => (
            <button
              key={item.item_id}
              type="button"
              className={cn(
                'mb-1.5 w-full rounded-md border p-2.5 text-left text-xs transition',
                selectedId === item.item_id
                  ? 'border-slate-900 bg-slate-900 text-white shadow-sm'
                  : 'border-slate-200 bg-white text-slate-800 hover:border-slate-300 hover:bg-white',
              )}
              onClick={() => setSelectedId(item.item_id)}
            >
              <div className="truncate font-medium">{item.title || '（未命名商品）'}</div>
              <div
                className={cn(
                  'mt-0.5 font-mono',
                  selectedId === item.item_id ? 'text-slate-300' : 'text-slate-500',
                )}
              >
                {item.item_id}
                {item.price ? ` · ¥${item.price}` : ''}
              </div>
              <div className="mt-1 flex gap-1.5">
                <span
                  className={cn(
                    'rounded px-1.5 py-0.5 text-[11px]',
                    item.has_notes
                      ? 'bg-emerald-100 text-emerald-800'
                      : 'bg-slate-200 text-slate-600',
                  )}
                >
                  {item.has_notes ? '已录文字' : '未录文字'}
                </span>
                <span className="rounded bg-sky-100 px-1.5 py-0.5 text-[11px] text-sky-800">
                  {item.image_count} 张图
                </span>
              </div>
            </button>
          ))}
          {!loadingList && items.length === 0 && (
            <p className="p-4 text-center text-xs text-slate-400">
              暂无已抓取商品；买家咨询或点击上方「从闲鱼拉取 / 手动登记」后将显示在此处。
            </p>
          )}
        </div>

        <div className="md:col-span-2">
          {!selectedId ? (
            <div className="rounded-lg border border-dashed border-slate-300 p-8 text-center text-sm text-slate-400">
              选择左侧商品，查看闲鱼抓取信息并录入补充文字与图片发送说明
            </div>
          ) : loadingDetail && detail?.item_id !== selectedId ? (
            <div className="p-6 text-sm text-slate-400">正在加载商品资料…</div>
          ) : (
            detail?.item_id === selectedId && (
              <div className="space-y-4">
                <div className="rounded-lg border border-slate-100 bg-slate-50/60 p-3 text-xs">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-mono font-semibold text-slate-800">
                      ID: {detail.item_id}
                    </span>
                    <button
                      type="button"
                      className="btn btn-secondary btn-xs"
                      disabled={syncingNew}
                      onClick={() => void handleSyncItem(detail.item_id)}
                    >
                      重新同步闲鱼快照
                    </button>
                  </div>
                  <div className="mt-1.5 flex flex-wrap gap-4 text-slate-600">
                    <span>价格：{detail.price || '—'}</span>
                    <span>成色：{detail.condition || '—'}</span>
                    <span>闲鱼原图：{detail.source_image_urls.length} 张</span>
                  </div>
                  {Object.keys(detail.attributes).length > 0 && (
                    <dl className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-slate-600">
                      {Object.entries(detail.attributes).map(([name, value]) => (
                        <div key={name} className="flex gap-1">
                          <dt className="text-slate-500">{name}</dt>
                          <dd>{value}</dd>
                        </div>
                      ))}
                    </dl>
                  )}
                  {detail.description && (
                    <p className="mt-2 whitespace-pre-wrap rounded bg-white p-2 text-slate-700">
                      {detail.description}
                    </p>
                  )}
                </div>

                <div className="space-y-3 rounded-md border border-slate-200 p-4">
                  <h3 className="text-xs font-semibold text-slate-800">文字资料与防串货识别词</h3>
                  <div className="grid gap-3 sm:grid-cols-2">
                    <label className="block text-xs text-slate-600">
                      商品名称
                      <input
                        className="input mt-1"
                        value={titleInput}
                        onChange={(e) => setTitleInput(e.target.value)}
                      />
                    </label>
                    <label className="block text-xs text-slate-600">
                      别名 / 识别关键词（逗号分隔，防跨商品串货）
                      <input
                        className="input mt-1"
                        placeholder="如：亚克力立牌, B款, 定制钥匙扣"
                        value={aliasesInput}
                        onChange={(e) => setAliasesInput(e.target.value)}
                      />
                    </label>
                  </div>
                  <label className="block text-xs text-slate-600">
                    补充文字资料（Agent 识别到该商品时自动调取）
                    <textarea
                      rows={5}
                      className="input mt-1"
                      placeholder="填写规格参数、材质说明、定制流程、常见问题与发货注意事项…"
                      value={notesInput}
                      onChange={(e) => setNotesInput(e.target.value)}
                    />
                  </label>
                  <div className="flex justify-end">
                    <button
                      type="button"
                      className="btn btn-primary btn-sm"
                      disabled={submitting}
                      onClick={() => setPending({ kind: 'save' })}
                    >
                      {submitting ? '保存中…' : '保存商品资料'}
                    </button>
                  </div>
                </div>

                <div className="space-y-3 rounded-md border border-slate-200 p-4">
                  <h3 className="text-xs font-semibold text-slate-800">
                    商品图片与发送说明（Agent 命中说明后自动调用发图端口）
                  </h3>
                  <form className="space-y-2.5" onSubmit={(e) => void handleUploadImage(e)}>
                    <div className="grid gap-2 sm:grid-cols-2">
                      <label className="block text-xs text-slate-600">
                        选择本地图片（PNG/JPG/WEBP/GIF，≤8MB）
                        <input
                          type="file"
                          accept="image/png,image/jpeg,image/webp,image/gif"
                          className="mt-1 block w-full text-xs text-slate-700"
                          onChange={handleFileChange}
                        />
                      </label>
                      <label className="block text-xs text-slate-600">
                        公网图片 URL（可选，真实通道直发备用）
                        <input
                          className="input input-sm mt-1"
                          placeholder="https://... 留空仅存本地文件"
                          value={publicUrlInput}
                          onChange={(e) => setPublicUrlInput(e.target.value)}
                        />
                      </label>
                    </div>
                    <div className="flex gap-2">
                      <input
                        aria-label="图片发送说明"
                        className="input flex-1"
                        placeholder="填写发送说明（如：买家问尺寸大小或规格对照时发送）"
                        value={sendNoteInput}
                        maxLength={300}
                        onChange={(e) => setSendNoteInput(e.target.value)}
                      />
                      <button
                        type="submit"
                        className="btn btn-primary btn-sm"
                        disabled={uploadingImage}
                      >
                        {uploadingImage ? '上传中…' : '上传图片'}
                      </button>
                    </div>
                  </form>

                  {detail.images.length > 0 ? (
                    <div className="grid gap-3 pt-2 sm:grid-cols-2">
                      {detail.images.map((img) => (
                        <div
                          key={img.image_id}
                          className="flex gap-3 rounded-md border border-slate-200 bg-slate-50 p-2.5"
                        >
                          <img
                            src={itemImageUrl(detail.item_id, img.image_id)}
                            alt={img.send_note}
                            className="h-16 w-16 shrink-0 rounded border border-slate-200 object-cover"
                          />
                          <div className="min-w-0 flex-1 text-xs">
                            <div className="font-mono text-slate-500">{img.image_id}</div>
                            <div className="mt-0.5 text-slate-800">{img.send_note}</div>
                            {img.public_url && (
                              <div className="mt-0.5 truncate text-[11px] text-emerald-700">
                                已配公网 URL
                              </div>
                            )}
                            <button
                              type="button"
                              className="mt-1.5 text-rose-600 hover:underline"
                              onClick={() => setPending({ kind: 'delete-image', image: img })}
                            >
                              删除图片
                            </button>
                          </div>
                        </div>
                      ))}
                    </div>
                  ) : (
                    <p className="text-xs text-slate-400">尚未上传商品补充图片。</p>
                  )}
                </div>
              </div>
            )
          )}
        </div>
      </div>

      <ConfirmDialog
        open={pending !== null}
        title={pending?.kind === 'save' ? '保存商品资料？' : '删除商品图片？'}
        confirmLabel={pending?.kind === 'save' ? '确认保存' : '确认删除'}
        loading={submitting}
        onConfirm={() => void confirmAction()}
        onCancel={() => setPending(null)}
      >
        {pending?.kind === 'save'
          ? '保存后将写入本地商品资料文件，Agent 下次识别到该商品即自动调取。'
          : `将删除图片 ${pending?.image.image_id ?? ''} 及其发送说明，此操作不可撤销。`}
      </ConfirmDialog>
    </section>
  );
}
