import { useCallback, useEffect, useState } from 'react';
import type { ChannelStatus, SyncProgress } from '../../shared/api';
import { getDesktopAPI } from '../api/desktop';
import { syncSellerItems } from '../api/rules';
import { syncConversations } from '../api/sessions';
import { ApiError, ipcErrorMessage, syncErrorMessage, toUserMessage } from '../api/errors';
import { getXianyuStatus, logoutXianyu } from '../api/xianyu';
import { useAuth } from '../auth/AuthProvider';
import ConfirmDialog from '../components/ConfirmDialog';
import Badge from '../components/ui/Badge';
import Button from '../components/ui/Button';
import Card from '../components/ui/Card';
import Icon from '../components/ui/Icon';
import PageHeader from '../components/ui/PageHeader';
import { toast } from '../stores/toastStore';
import { cn, formatTime } from '../utils/format';

const syncLabels = {
  waiting: ['等待连接', 'neutral'],
  running: ['同步中', 'info'],
  ok: ['已完成', 'success'],
  partial: ['部分完成', 'warning'],
  error: ['同步失败', 'danger'],
} as const;

function SyncRow({
  kind,
  progress,
  disabled,
  onRetry,
}: {
  kind: 'items' | 'conversations';
  progress: SyncProgress;
  disabled: boolean;
  onRetry: () => Promise<void>;
}) {
  const [retrying, setRetrying] = useState(false);
  const [label, tone] = syncLabels[progress.state];
  const title = kind === 'items' ? '在售商品' : '历史消息';
  return (
    <div className="flex flex-wrap items-center justify-between gap-3 py-3">
      <div className="space-y-1">
        <div className="flex flex-wrap items-center gap-2 text-sm font-medium text-slate-800">
          {title}
          <Badge tone={tone}>{label}</Badge>
          {progress.state !== 'waiting' && (
            <span className="text-xs tabular-nums text-slate-600">
              {kind === 'items' ? `已保存 ${progress.count} 件` : `新增 ${progress.count} 条`}
            </span>
          )}
        </div>
        {progress.detail && <p className="text-xs text-amber-800">{progress.detail}</p>}
      </div>
      <div className="flex items-center gap-3 text-xs text-slate-500">
        {progress.finished_at && (
          <time dateTime={progress.finished_at}>{formatTime(progress.finished_at)}</time>
        )}
        {['error', 'partial'].includes(progress.state) && (
          <Button
            size="sm"
            disabled={disabled}
            loading={retrying}
            aria-label={`重试${title}同步`}
            onClick={() => {
              setRetrying(true);
              void onRetry().finally(() => setRetrying(false));
            }}
          >
            重试
          </Button>
        )}
      </div>
    </div>
  );
}

/**
 * 页面 1：登录态管理（AGENTS.md §11.5 / §13.2）
 * - 展示通道类型、连接状态、Cookie 已配置/未配置与脱敏账号，绝不回显或缓存 Cookie 明文；
 * - 展示本地记录的保存时间与「按保存时间估算」的预计过期时间（非平台权威值）；
 * - 提供主动登出入口（删除本机钥匙串中的 Cookie，不触达闲鱼服务端）。
 */
export default function LoginPage() {
  const desktopApi = getDesktopAPI();
  const [status, setStatus] = useState<ChannelStatus | null>(null);
  const [loading, setLoading] = useState(true);
  const { session } = useAuth();
  const [switching, setSwitching] = useState(false);
  const [autoLoggingIn, setAutoLoggingIn] = useState(false);
  const [loggingOut, setLoggingOut] = useState(false);
  const [confirmLogout, setConfirmLogout] = useState(false);
  const [lastResult, setLastResult] = useState<{ ok: boolean; text: string } | null>(null);

  const load = useCallback(async (signal?: AbortSignal): Promise<void> => {
    setLoading(true);
    try {
      setStatus(await getXianyuStatus(signal));
    } catch (error) {
      if (error instanceof ApiError && error.kind === 'aborted') return;
      toast.error(toUserMessage(error));
    } finally {
      if (!signal?.aborted) setLoading(false);
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void load(controller.signal);
    return () => controller.abort();
  }, [load]);

  const handleAutoLogin = async (): Promise<void> => {
    if (!desktopApi) return;
    setAutoLoggingIn(true);
    setLastResult(null);
    try {
      const res = await desktopApi.xianyu.openLogin();
      if (!res.ok) {
        if (res.code === 'login_cancelled') {
          toast.info(ipcErrorMessage(res.code));
        } else {
          const text = ipcErrorMessage(res.code);
          setLastResult({ ok: false, text });
          toast.error(text);
        }
        return;
      }
      const suffix = res.data.channel_reconnected ? '，真实通道已重连' : '';
      const text = `${res.data.message || '扫码登录成功，已自动保存 Cookie 至系统钥匙串'}${suffix}`;
      setLastResult({ ok: true, text });
      toast.success(text);
      await load();
    } catch (error) {
      toast.error(toUserMessage(error));
    } finally {
      setAutoLoggingIn(false);
    }
  };

  const handleLogout = async (): Promise<void> => {
    setLoggingOut(true);
    try {
      const res = await logoutXianyu();
      setLastResult({ ok: true, text: res.message || '已登出并删除本机保存的 Cookie' });
      toast.success(res.message || '已登出并删除本机保存的 Cookie');
      await load();
    } catch (error) {
      toast.error(toUserMessage(error));
    } finally {
      setLoggingOut(false);
      setConfirmLogout(false);
    }
  };

  useEffect(() => {
    if (status?.backend !== 'pyxianyu' || !status.cookie_configured) return;
    const controller = new AbortController();
    const timer = window.setInterval(() => void load(controller.signal), 5000);
    return () => {
      controller.abort();
      window.clearInterval(timer);
    };
  }, [status?.backend, status?.cookie_configured, load]);

  const retrySync = async (kind: 'items' | 'conversations') => {
    try {
      if (kind === 'items') await syncSellerItems();
      else await syncConversations();
    } catch (error) {
      toast.error(syncErrorMessage(error));
    } finally {
      await load();
    }
  };

  const switchBackend = async (): Promise<void> => {
    if (!desktopApi || !session) return;
    setSwitching(true);
    try {
      const saved = await desktopApi.config.setAdapterField(
        session.token,
        'xianyu_default',
        'XIANYU_BACKEND',
        'pyxianyu',
      );
      if (!saved.ok) return void toast.error(ipcErrorMessage(saved.code));
      if (!saved.data.ok) return void toast.error(saved.data.message || '保存配置失败');
      const restart = await desktopApi.backend.restart();
      if (!restart.ok || restart.data.phase !== 'ready') {
        toast.error('配置已保存，后端未就绪，请检查后端状态后重试。');
        return;
      }
      await load();
    } catch (error) {
      toast.error(toUserMessage(error));
    } finally {
      setSwitching(false);
    }
  };

  return (
    <div className="page-shell max-w-5xl">
      <PageHeader
        eyebrow="通道与配置"
        title="登录态管理"
        description="闲鱼登录 Cookie 仅经真实校验后存入系统钥匙串，界面只展示脱敏账号与配置状态。"
        actions={
          <Button
            variant="secondary"
            size="sm"
            loading={loading}
            icon={<Icon name="refresh" size={14} />}
            onClick={() => void load()}
          >
            {loading ? '刷新中…' : '刷新状态'}
          </Button>
        }
      />

      <Card
        title="当前通道与登录态"
        description="状态由本地后端读取钥匙串后返回，不经过渲染层保存。"
        className="mb-4"
      >
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
          <div className="rounded-lg border border-slate-100 bg-slate-50/70 p-3">
            <div className="text-[11px] text-slate-500">通道后端</div>
            <div className="mt-1 font-mono text-sm font-medium text-slate-900">
              {status?.backend ?? '—'}
            </div>
          </div>
          <div className="rounded-lg border border-slate-100 bg-slate-50/70 p-3">
            <div className="text-[11px] text-slate-500">连接状态</div>
            <div className="mt-1">
              {status ? (
                <Badge tone={status.connected ? 'success' : 'neutral'}>
                  {status.connected ? '已连接' : '未连接'}
                </Badge>
              ) : (
                <span className="text-slate-400">—</span>
              )}
            </div>
          </div>
          <div className="rounded-lg border border-slate-100 bg-slate-50/70 p-3">
            <div className="text-[11px] text-slate-500">钥匙串 Cookie</div>
            <div className="mt-1">
              {status ? (
                <Badge tone={status.cookie_configured ? 'success' : 'warning'}>
                  {status.cookie_configured ? '已配置' : '未配置'}
                </Badge>
              ) : (
                <span className="text-slate-400">—</span>
              )}
            </div>
          </div>
          <div className="rounded-lg border border-slate-100 bg-slate-50/70 p-3">
            <div className="text-[11px] text-slate-500">脱敏账号</div>
            <div className="mt-1 font-mono text-sm text-slate-900">{status?.unb_masked ?? '—'}</div>
          </div>
        </div>

        {status?.last_error && (
          <p role="alert" className="mt-3 text-xs text-rose-700">
            {status.last_error}
          </p>
        )}
        {status?.backend === 'pyxianyu' && status.cookie_configured && status.sync && (
          <div aria-live="polite" className="mt-3 divide-y divide-slate-100">
            {(['items', 'conversations'] as const).map((kind) => {
              const progress = status.sync?.[kind];
              return progress ? (
                <SyncRow
                  key={kind}
                  kind={kind}
                  progress={progress}
                  disabled={
                    loggingOut || autoLoggingIn || (kind === 'conversations' && !status.connected)
                  }
                  onRetry={() => retrySync(kind)}
                />
              ) : null;
            })}
          </div>
        )}
        {status?.backend === 'mock' && status.cookie_configured && desktopApi && (
          <div className="mt-3 flex flex-wrap items-center justify-between gap-3 rounded-lg bg-amber-50 p-3">
            <p className="max-w-lg text-xs leading-relaxed text-amber-900">
              当前为模拟模式。切换将重启后端，自动同步商品和历史会话，并对新消息启用真实自动回复。内存会话的暂停状态会随重启清空。
            </p>
            <Button
              size="sm"
              loading={switching}
              disabled={!session || loggingOut || autoLoggingIn}
              onClick={() => void switchBackend()}
            >
              切换到真实闲鱼并重启后端
            </Button>
          </div>
        )}
        {status?.auth_detail && (
          <p className="mt-3 text-xs leading-relaxed text-slate-600">
            状态说明：{status.auth_detail}
          </p>
        )}

        <div className="mt-4 flex flex-wrap items-center justify-between gap-3 border-t border-slate-100 pt-3 text-xs text-slate-500">
          <div className="space-y-0.5">
            <div>Cookie 保存时间：{status?.saved_at ? formatTime(status.saved_at) : '未记录'}</div>
            <div>
              预计过期时间（按保存时间估算，非平台权威值）：
              {status?.expires_at ? formatTime(status.expires_at) : '未记录'}
            </div>
          </div>
          <Button
            variant="secondary"
            size="sm"
            disabled={!status?.cookie_configured || switching || autoLoggingIn}
            loading={loggingOut}
            onClick={() => setConfirmLogout(true)}
          >
            {loggingOut ? '登出中…' : '主动登出'}
          </Button>
        </div>
      </Card>

      <Card
        title="更新闲鱼登录 Cookie"
        description="在独立窗口扫码。验证成功后，登录凭据仅保存在 Windows 系统钥匙串。"
        actions={
          desktopApi ? (
            <Button
              variant="primary"
              loading={autoLoggingIn}
              disabled={switching || loggingOut}
              icon={<Icon name="external" size={15} />}
              onClick={() => void handleAutoLogin()}
            >
              {autoLoggingIn ? '等待扫码登录…' : '打开闲鱼扫码登录（自动抓取）'}
            </Button>
          ) : undefined
        }
      >
        {lastResult && (
          <p
            role={lastResult.ok ? 'status' : 'alert'}
            className={cn(
              'mb-3 rounded-lg px-3 py-2 text-xs',
              lastResult.ok ? 'bg-emerald-50 text-emerald-800' : 'bg-rose-50 text-rose-800',
            )}
          >
            {lastResult.text}
          </p>
        )}

        <div className="grid gap-3 sm:grid-cols-3">
          {[
            {
              step: '01',
              title: '打开扫码窗口',
              text: '使用独立临时会话，不读取浏览器已有登录态。',
            },
            { step: '02', title: '手机扫码确认', text: '二维码只在独立窗口展示，不经过渲染进程。' },
            {
              step: '03',
              title: '自动校验保存',
              text: '主进程提取 Cookie → 后端在线校验 → 系统钥匙串。',
            },
          ].map((item) => (
            <div key={item.step} className="rounded-lg border border-slate-100 bg-slate-50/60 p-3">
              <div className="font-mono text-[11px] text-brand-600">{item.step}</div>
              <div className="mt-1 text-xs font-medium text-slate-800">{item.title}</div>
              <p className="mt-0.5 text-[11px] leading-relaxed text-slate-500">{item.text}</p>
            </div>
          ))}
        </div>

        {!desktopApi && <p className="mt-3 text-xs">请在桌面应用中打开扫码窗口。</p>}
      </Card>

      <ConfirmDialog
        open={confirmLogout}
        title="确认登出闲鱼？"
        confirmLabel="确认登出"
        loading={loggingOut}
        onConfirm={() => void handleLogout()}
        onCancel={() => setConfirmLogout(false)}
      >
        将删除本机系统钥匙串中保存的闲鱼 Cookie
        并断开真实通道；不会影响闲鱼账号本身，需要重新登录后才能自动回复。
      </ConfirmDialog>
    </div>
  );
}
