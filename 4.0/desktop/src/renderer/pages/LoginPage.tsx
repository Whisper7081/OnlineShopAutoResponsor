import { useCallback, useEffect, useState } from 'react';
import type { ChannelStatus } from '../../shared/api';
import { getDesktopAPI } from '../api/desktop';
import { ApiError, ipcErrorMessage, toUserMessage } from '../api/errors';
import { getXianyuStatus, logoutXianyu, submitXianyuLogin } from '../api/xianyu';
import ConfirmDialog from '../components/ConfirmDialog';
import Badge from '../components/ui/Badge';
import Button from '../components/ui/Button';
import Card from '../components/ui/Card';
import Icon from '../components/ui/Icon';
import PageHeader from '../components/ui/PageHeader';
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
            disabled={!status?.cookie_configured}
            loading={loggingOut}
            onClick={() => setConfirmLogout(true)}
          >
            {loggingOut ? '登出中…' : '主动登出'}
          </Button>
        </div>
      </Card>

      <Card
        title="更新闲鱼登录 Cookie"
        description="推荐直接打开内置登录窗口扫码，系统会自动抓取 Cookie 并送本地后端校验后写入钥匙串（无需 F12）。"
        actions={
          desktopApi ? (
            <Button
              variant="primary"
              loading={autoLoggingIn}
              disabled={submitting}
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

        <details
          className="mt-4 rounded-lg border border-slate-200 bg-slate-50/60 p-3"
          open={!desktopApi}
        >
          <summary className="cursor-pointer text-xs font-medium text-slate-700">
            手动粘贴浏览器 Cookie（备用方式）
          </summary>
          <ol className="mt-2 list-inside list-decimal space-y-1 text-xs leading-relaxed text-slate-500">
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
                className="input mt-1"
                placeholder="粘贴包含 unb / _m_h5_tk 等字段的完整 Cookie"
                value={cookieInput}
                disabled={submitting}
                onChange={(e) => setCookieInput(e.target.value)}
              />
            </label>
            <div className="flex justify-end">
              <Button
                variant="primary"
                loading={submitting}
                disabled={!cookieInput.trim()}
                onClick={() => setConfirmOpen(true)}
              >
                {submitting ? '校验并保存中…' : '校验并保存 Cookie'}
              </Button>
            </div>
          </div>
        </details>
      </Card>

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
        将删除本机系统钥匙串中保存的闲鱼 Cookie
        并断开真实通道；不会影响闲鱼账号本身，需要重新登录后才能自动回复。
      </ConfirmDialog>
    </div>
  );
}
