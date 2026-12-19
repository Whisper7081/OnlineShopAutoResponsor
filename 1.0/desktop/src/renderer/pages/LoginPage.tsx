import { useCallback, useEffect, useState } from 'react';
import type { ChannelStatus } from '../../shared/api';
import { getDesktopAPI } from '../api/desktop';
import { ApiError, ipcErrorMessage, toUserMessage } from '../api/errors';
import { getXianyuStatus, logoutXianyu, submitXianyuLogin } from '../api/xianyu';
import ConfirmDialog from '../components/ConfirmDialog';
import { toast } from '../stores/toastStore';
import { cn, formatTime } from '../utils/format';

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
  const [cookieInput, setCookieInput] = useState('');
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [submitting, setSubmitting] = useState(false);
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

  const handleLogin = async (): Promise<void> => {
    const raw = cookieInput.trim();
    if (!raw) {
      setConfirmOpen(false);
      toast.error('请先粘贴浏览器 Cookie');
      return;
    }
    setSubmitting(true);
    setLastResult(null);
    try {
      const res = await submitXianyuLogin(raw);
      // 无论成功或失败均立即清空输入框，不在渲染进程留存凭证
      setCookieInput('');
      if (res.ok) {
        const suffix = res.channel_reconnected ? '，真实通道已重连' : '';
        const text = `${res.message || '登录态校验通过并已写入系统钥匙串'}${suffix}`;
        setLastResult({ ok: true, text });
        toast.success(text);
        await load();
      } else {
        const text = res.message || 'Cookie 校验未通过，请重新复制';
        setLastResult({ ok: false, text });
        toast.error(text);
      }
    } catch (error) {
      setCookieInput('');
      toast.error(toUserMessage(error));
    } finally {
      setSubmitting(false);
      setConfirmOpen(false);
    }
  };

  return (
    <div className="mx-auto max-w-3xl space-y-5">
      <header className="flex items-center justify-between">
        <div>
          <h1 className="text-lg font-semibold">登录态管理</h1>
          <p className="text-xs text-slate-500">
            闲鱼登录 Cookie 仅经真实校验后存入系统钥匙串，界面只展示脱敏账号与配置状态。
          </p>
        </div>
        <button
          type="button"
          className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs text-slate-700 hover:bg-slate-50 disabled:opacity-50"
          disabled={loading}
          onClick={() => void load()}
        >
          {loading ? '刷新中…' : '刷新状态'}
        </button>
      </header>

      <section className="rounded-lg border border-slate-200 bg-white p-5">
        <h2 className="mb-3 text-sm font-semibold text-slate-800">当前通道与登录态</h2>
        <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
          <div className="rounded-md bg-slate-50 p-3">
            <div className="text-xs text-slate-500">通道后端</div>
            <div className="mt-1 font-mono text-sm font-medium text-slate-900">
              {status?.backend ?? '—'}
            </div>
          </div>
          <div className="rounded-md bg-slate-50 p-3">
            <div className="text-xs text-slate-500">连接状态</div>
            <div className="mt-1">
              <span
                className={cn(
                  'inline-block rounded px-2 py-0.5 text-xs font-medium',
                  status?.connected
                    ? 'bg-emerald-100 text-emerald-800'
                    : 'bg-slate-200 text-slate-700',
                )}
              >
                {status ? (status.connected ? '已连接' : '未连接') : '—'}
              </span>
            </div>
          </div>
          <div className="rounded-md bg-slate-50 p-3">
            <div className="text-xs text-slate-500">钥匙串 Cookie</div>
            <div className="mt-1">
              <span
                className={cn(
                  'inline-block rounded px-2 py-0.5 text-xs font-medium',
                  status?.cookie_configured
                    ? 'bg-emerald-100 text-emerald-800'
                    : 'bg-amber-100 text-amber-800',
                )}
              >
                {status ? (status.cookie_configured ? '已配置' : '未配置') : '—'}
              </span>
            </div>
          </div>
          <div className="rounded-md bg-slate-50 p-3">
            <div className="text-xs text-slate-500">脱敏账号</div>
            <div className="mt-1 font-mono text-sm text-slate-900">
              {status?.unb_masked ?? '—'}
            </div>
          </div>
        </div>
        {status?.auth_detail && (
          <p className="mt-3 text-xs text-slate-600">状态说明：{status.auth_detail}</p>
        )}
        <div className="mt-4 flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-3 text-xs text-slate-500">
          <div className="space-y-0.5">
            <div>
              Cookie 保存时间：
              {status?.saved_at ? formatTime(status.saved_at) : '未记录'}
            </div>
            <div>
              预计过期时间（按保存时间估算，非平台权威值）：
              {status?.expires_at ? formatTime(status.expires_at) : '未记录'}
            </div>
          </div>
          <button
            type="button"
            disabled={!status?.cookie_configured || loggingOut}
            className="rounded border border-slate-300 bg-white px-3 py-1 text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
            onClick={() => setConfirmLogout(true)}
          >
            {loggingOut ? '登出中…' : '主动登出'}
          </button>
        </div>
      </section>

      <section className="rounded-lg border border-slate-200 bg-white p-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-sm font-semibold text-slate-800">更新闲鱼登录 Cookie</h2>
            <p className="mt-1 text-xs text-slate-500">
              推荐直接打开内置登录窗口扫码，系统会自动抓取 Cookie 并送本地后端校验后写入钥匙串（无需 F12）。
            </p>
          </div>
          {desktopApi && (
            <button
              type="button"
              className="rounded-md bg-slate-900 px-4 py-2 text-sm text-white hover:bg-slate-700 disabled:opacity-50"
              disabled={autoLoggingIn || submitting}
              onClick={() => void handleAutoLogin()}
            >
              {autoLoggingIn ? '等待扫码登录…' : '打开闲鱼扫码登录（自动抓取）'}
            </button>
          )}
        </div>

        {lastResult && (
          <p
            role={lastResult.ok ? 'status' : 'alert'}
            className={cn(
              'mt-3 rounded px-3 py-2 text-xs',
              lastResult.ok ? 'bg-emerald-50 text-emerald-800' : 'bg-rose-50 text-rose-800',
            )}
          >
            {lastResult.text}
          </p>
        )}

        <details className="mt-4 rounded-md border border-slate-200 bg-slate-50 p-3" open={!desktopApi}>
          <summary className="cursor-pointer text-xs font-medium text-slate-700">
            手动粘贴浏览器 Cookie（备用方式）
          </summary>
          <ol className="mt-2 list-inside list-decimal space-y-1 text-xs text-slate-500">
            <li>在浏览器登录闲鱼网页版（goofish.com），建议使用测试小号。</li>
            <li>按 F12 打开开发者工具 → Network，任选一条接口请求复制请求头里的完整 Cookie。</li>
            <li>粘贴到下方输入框并提交，后端将先在线校验有效性，通过后才写入系统钥匙串。</li>
          </ol>

          <div className="mt-3 space-y-3">
            <label className="block text-xs text-slate-600">
              浏览器 Cookie（掩码输入，提交后自动清空）
              <input
                type="password"
                autoComplete="off"
                className="mt-1 w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900"
                placeholder="粘贴包含 unb / _m_h5_tk 等字段的完整 Cookie"
                value={cookieInput}
                disabled={submitting}
                onChange={(e) => setCookieInput(e.target.value)}
              />
            </label>
            <div className="flex justify-end">
              <button
                type="button"
                className="rounded-md bg-slate-900 px-4 py-1.5 text-sm text-white hover:bg-slate-700 disabled:opacity-50"
                disabled={submitting || !cookieInput.trim()}
                onClick={() => setConfirmOpen(true)}
              >
                {submitting ? '校验并保存中…' : '校验并保存 Cookie'}
              </button>
            </div>
          </div>
        </details>
      </section>

      <ConfirmDialog
        open={confirmOpen}
        title="校验并更新登录态？"
        confirmLabel="确认提交"
        loading={submitting}
        onConfirm={() => void handleLogin()}
        onCancel={() => setConfirmOpen(false)}
      >
        将把输入的 Cookie 发往本机后端进行在线校验；只有校验通过才会覆盖系统钥匙串中的登录态。
      </ConfirmDialog>

      <ConfirmDialog
        open={confirmLogout}
        title="确认登出闲鱼？"
        confirmLabel="确认登出"
        loading={loggingOut}
        onConfirm={() => void handleLogout()}
        onCancel={() => setConfirmLogout(false)}
      >
        将删除本机系统钥匙串中保存的闲鱼 Cookie 并断开真实通道；不会影响闲鱼账号本身，需要重新登录后才能自动回复。
      </ConfirmDialog>
    </div>
  );
}
