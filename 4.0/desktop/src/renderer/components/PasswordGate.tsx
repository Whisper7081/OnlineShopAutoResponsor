import { useEffect, useState, type FormEvent, type ReactNode } from 'react';
import type { AuthSession, AuthStatus } from '../../shared/config';
import type { IpcResult } from '../../shared/ipc';
import { getDesktopAPI } from '../api/desktop';
import { ipcErrorMessage } from '../api/errors';
import Icon from './ui/Icon';

interface PasswordGateProps {
  status: AuthStatus | null;
  loading: boolean;
  loadError: string | null;
  refreshStatus: () => Promise<AuthStatus | null>;
  onUnlocked(session: AuthSession): void;
}

type GateMode = 'verify' | 'setup' | 'recover';

const MIN_LEN = 6;
const MIN_ANSWER_LEN = 2;

function formatRetry(seconds: number): string {
  const safe = Math.max(0, Math.floor(seconds));
  const minutes = Math.floor(safe / 60);
  const rest = safe % 60;
  return `${String(minutes).padStart(2, '0')}:${String(rest).padStart(2, '0')}`;
}

/**
 * 身份验证页（应用级）：
 * - 首次使用：设置管理密码 + 自行填写找回问题与答案；
 * - 已设密码：输入密码，连续 3 次错误后按 5 / 10 / 15 分钟阶梯锁定；
 * - 受信任设备可勾选“记住此设备”，下次打开自动登录；
 * - 忘记密码：回答预设的找回问题后重置密码。
 */
export default function PasswordGate({
  status,
  loading,
  loadError,
  refreshStatus,
  onUnlocked,
}: PasswordGateProps) {
  const api = getDesktopAPI();
  const [mode, setMode] = useState<GateMode>('verify');
  const [password, setPassword] = useState('');
  const [confirm, setConfirm] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [question, setQuestion] = useState('');
  const [answer, setAnswer] = useState('');
  const [confirmAnswer, setConfirmAnswer] = useState('');
  const [remember, setRemember] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [fallbackLock, setFallbackLock] = useState(0);

  const serverLocked = (status?.retryAfterSeconds ?? 0) > 0;
  const lockSeconds = serverLocked ? (status?.retryAfterSeconds ?? 0) : fallbackLock;
  const locked = lockSeconds > 0;

  // 首次进入或密码被设置/清除后切换到对应模式
  useEffect(() => {
    if (loading) return;
    if (status && !status.hasPassword) setMode('setup');
    else if (status?.hasPassword && mode === 'setup') setMode('verify');
  }, [loading, status, mode]);

  // 锁定倒计时：服务端提供 retryAfterSeconds，每秒刷新状态
  useEffect(() => {
    if (lockSeconds <= 0) return;
    const timer = setInterval(() => {
      if (serverLocked) {
        void refreshStatus();
      } else {
        setFallbackLock((value) => Math.max(0, value - 1));
      }
    }, 1000);
    return () => clearInterval(timer);
  }, [lockSeconds > 0, serverLocked, refreshStatus]); // eslint-disable-line react-hooks/exhaustive-deps

  const clearSecrets = (): void => {
    setPassword('');
    setConfirm('');
    setAnswer('');
    setConfirmAnswer('');
  };

  const handleFailure = async (
    result: Extract<IpcResult<AuthSession>, { ok: false }>,
    wrongMessage: string,
  ): Promise<void> => {
    clearSecrets();
    if (result.code === 'locked') {
      setError(null);
      setFallbackLock(result.retryAfterSeconds ?? 0);
      await refreshStatus();
      return;
    }
    const refreshed = await refreshStatus();
    const remaining =
      result.attemptsRemaining ?? refreshed?.attemptsRemaining ?? undefined;
    if (result.code === 'invalid_password' || result.code === 'recovery_invalid') {
      setError(
        remaining !== undefined && remaining > 0
          ? `${wrongMessage}，还可尝试 ${remaining} 次`
          : wrongMessage,
      );
    } else {
      setError(ipcErrorMessage(result.code, result.retryAfterSeconds));
    }
  };

  const handleVerify = async (): Promise<void> => {
    if (!password) {
      setError('请输入管理密码');
      return;
    }
    setError(null);
    setSubmitting(true);
    try {
      const result = await api!.auth.verify(password);
      if (!result.ok) {
        await handleFailure(result, '密码错误');
        return;
      }
      clearSecrets();
      if (remember) await api!.auth.rememberDevice(result.data.token);
      onUnlocked(result.data);
    } finally {
      setSubmitting(false);
    }
  };

  const handleSetup = async (): Promise<void> => {
    if (password.length < MIN_LEN) {
      setError('密码长度不能少于 6 位');
      return;
    }
    if (password !== confirm) {
      setError('两次输入的密码不一致');
      return;
    }
    if (question.trim().length < 2) {
      setError('请填写找回密码的问题（至少 2 个字）');
      return;
    }
    if (answer.trim().length < MIN_ANSWER_LEN) {
      setError('请填写找回密码的答案（至少 2 个字）');
      return;
    }
    if (answer.trim() !== confirmAnswer.trim()) {
      setError('两次输入的找回答案不一致');
      return;
    }
    setError(null);
    setSubmitting(true);
    try {
      const result = await api!.auth.setup(password, question.trim(), answer);
      if (!result.ok) {
        await handleFailure(result, '设置失败');
        return;
      }
      clearSecrets();
      onUnlocked(result.data);
    } finally {
      setSubmitting(false);
    }
  };

  const handleRecover = async (): Promise<void> => {
    if (!answer.trim()) {
      setError('请输入找回答案');
      return;
    }
    if (password.length < MIN_LEN) {
      setError('新密码长度不能少于 6 位');
      return;
    }
    if (password !== confirm) {
      setError('两次输入的新密码不一致');
      return;
    }
    setError(null);
    setSubmitting(true);
    try {
      const result = await api!.auth.recover(answer, password);
      if (!result.ok) {
        await handleFailure(result, '找回答案不正确');
        return;
      }
      clearSecrets();
      setMode('verify');
      onUnlocked(result.data);
    } finally {
      setSubmitting(false);
    }
  };

  const handleSubmit = (event: FormEvent<HTMLFormElement>): void => {
    event.preventDefault();
    if (locked || submitting) return;
    if (mode === 'setup') void handleSetup();
    else if (mode === 'recover') void handleRecover();
    else void handleVerify();
  };

  const switchMode = (next: GateMode): void => {
    if (submitting) return;
    setMode(next);
    setError(null);
    clearSecrets();
  };

  if (!api) {
    return (
      <AuthFrame
        icon="shieldLock"
        title="请在桌面客户端中打开"
        description="身份验证依赖本机系统安全存储，请使用安装后的桌面客户端。"
      />
    );
  }

  if (loading) {
    return (
      <AuthFrame
        icon="shieldLock"
        title="闲鱼客服助手"
        description="正在检查身份验证状态…"
      />
    );
  }

  if (loadError && !status) {
    return (
      <AuthFrame icon="alert" title="无法读取身份验证状态" description={loadError} tone="danger" />
    );
  }

  const setup = mode === 'setup';
  const recovering = mode === 'recover';
  const title = setup ? '首次使用，先设置管理密码' : recovering ? '找回管理密码' : '欢迎回来';
  const description = setup
    ? '密码用于保护全部配置与密钥。请同时设置只有您知道答案的找回问题，忘记密码时可通过它重置。'
    : recovering
      ? '回答首次设置时填写的找回问题，然后设置一个新的管理密码。'
      : '输入管理密码以验证身份。验证通过后，本次使用无需再次验证。';

  return (
    <AuthShell>
      <div className="mb-5 flex items-start justify-between gap-4">
        <div>
          <div className="mb-3 flex items-center gap-2 text-[11px] font-semibold uppercase tracking-[0.16em] text-accent-600">
            <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-accent-600 text-white shadow-sm">
              <Icon name="chat" size={15} strokeWidth={1.9} />
            </span>
            闲鱼客服助手
          </div>
          <h1 className="text-xl font-semibold tracking-tight text-ink">{title}</h1>
          <p className="mt-1.5 text-xs leading-relaxed text-slate-500">{description}</p>
        </div>
        <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-2xl bg-slate-900 text-brand-400 shadow-sm">
          <Icon name="lock" size={20} />
        </span>
      </div>

      {(locked || error) && (
        <div
          role="alert"
          className={
            locked
              ? 'mb-4 rounded-xl border border-amber-200 bg-amber-50 px-3.5 py-2.5 text-xs leading-relaxed text-amber-800'
              : 'mb-4 rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-xs leading-relaxed text-rose-700'
          }
        >
          {locked
            ? `连续输错次数过多，已锁定。请在 ${formatRetry(lockSeconds)} 后重试（第 ${status?.lockoutStage || 1} 次锁定，每次锁定 5 / 10 / 15 分钟逐次递增）。`
            : error}
        </div>
      )}

      <form className="space-y-3.5" onSubmit={handleSubmit} noValidate>
        {setup && (
          <>
            <Field label="找回密码问题（自己填写，例如：我的第一只宠物叫什么？）">
              <input
                className="input mt-1.5"
                value={question}
                maxLength={100}
                disabled={submitting}
                placeholder="填写只有您知道答案的问题"
                onChange={(e) => setQuestion(e.target.value)}
              />
            </Field>
            <div className="grid gap-3.5 sm:grid-cols-2">
              <Field label="找回答案">
                <input
                  className="input mt-1.5"
                  value={answer}
                  maxLength={128}
                  autoComplete="off"
                  disabled={submitting}
                  onChange={(e) => setAnswer(e.target.value)}
                />
              </Field>
              <Field label="确认找回答案">
                <input
                  className="input mt-1.5"
                  value={confirmAnswer}
                  maxLength={128}
                  autoComplete="off"
                  disabled={submitting}
                  onChange={(e) => setConfirmAnswer(e.target.value)}
                />
              </Field>
            </div>
            <p className="-mt-1 text-[11px] leading-relaxed text-slate-400">
              找回答案仅以不可逆哈希保存在本机安全存储中；请牢记答案（不区分大小写）。
            </p>
          </>
        )}

        {recovering && (
          <div className="rounded-xl border border-slate-200 bg-slate-50/80 px-3.5 py-3">
            <div className="text-[11px] font-medium text-slate-400">找回密码的问题</div>
            <div className="mt-1 text-sm font-medium text-slate-800">
              {status?.hasRecovery && status.recoveryQuestion
                ? status.recoveryQuestion
                : '尚未设置找回问题'}
            </div>
            {!status?.hasRecovery && (
              <p className="mt-1.5 text-[11px] leading-relaxed text-slate-500">
                请先使用密码登录，然后在「系统设置 → 安全」中设置找回问题与答案。
              </p>
            )}
          </div>
        )}

        {recovering && status?.hasRecovery && (
          <Field label="找回答案">
            <input
              className="input mt-1.5"
              value={answer}
              maxLength={128}
              autoComplete="off"
              autoFocus
              disabled={submitting || locked}
              onChange={(e) => setAnswer(e.target.value)}
            />
          </Field>
        )}

        <Field
          label={
            setup
              ? '设置管理密码（≥ 6 位）'
              : recovering
                ? '新管理密码（至少 6 位）'
                : '管理密码'
          }
        >
            <div className="relative mt-1.5">
              <input
                type={showPassword ? 'text' : 'password'}
                autoComplete={setup || recovering ? 'new-password' : 'current-password'}
                className="input pr-12"
                value={password}
                autoFocus={!recovering}
                disabled={submitting || locked}
                onChange={(e) => setPassword(e.target.value)}
              />
              <button
                type="button"
                className="absolute inset-y-0 right-1 my-auto h-7 rounded-md px-2 text-[11px] font-medium text-slate-500 transition-colors hover:bg-slate-100 hover:text-slate-800 disabled:opacity-50"
                disabled={submitting}
                aria-label={showPassword ? '隐藏密码' : '显示密码'}
                onClick={() => setShowPassword((value) => !value)}
              >
                {showPassword ? '隐藏' : '显示'}
              </button>
            </div>
        </Field>

        {(setup || recovering) && (
          <Field label={setup ? '确认管理密码' : '确认新密码'}>
            <input
              type={showPassword ? 'text' : 'password'}
              autoComplete="new-password"
              className="input mt-1.5"
              value={confirm}
              disabled={submitting || locked}
              onChange={(e) => setConfirm(e.target.value)}
            />
          </Field>
        )}

        {!setup && !recovering && status && !locked && (
          <div className="flex items-center justify-between gap-3 pt-0.5 text-[11px]">
            <span className="text-slate-400">
              还剩 {status.attemptsRemaining} 次尝试机会
            </span>
            <button
              type="button"
              className="font-medium text-accent-700 hover:text-accent-600 disabled:opacity-50"
              disabled={submitting}
              onClick={() => switchMode('recover')}
            >
              忘记密码？
            </button>
          </div>
        )}

        {!setup && !recovering && (
          <label className="flex cursor-pointer items-start gap-2.5 rounded-xl border border-slate-200 bg-slate-50/70 px-3.5 py-3">
            <input
              type="checkbox"
              className="mt-0.5"
              checked={remember}
              disabled={submitting}
              onChange={(e) => setRemember(e.target.checked)}
            />
            <span className="min-w-0">
              <span className="block text-xs font-medium text-slate-700">
                在此受信任设备上记住登录
              </span>
              <span className="mt-0.5 block text-[11px] leading-relaxed text-slate-400">
                下次打开应用将自动登录；可随时在「系统设置 → 安全」中关闭。
              </span>
            </span>
          </label>
        )}

        <button
          type="submit"
          className="btn btn-primary mt-1 h-10 w-full rounded-xl text-sm shadow-sm"
          disabled={submitting || locked || (recovering && !status?.hasRecovery)}
        >
          {submitting
            ? setup
              ? '保存中…'
              : recovering
                ? '重置中…'
                : '验证中…'
            : locked
              ? `已锁定 ${formatRetry(lockSeconds)}`
              : setup
                ? '保存密码并进入'
                : recovering
                  ? '重置密码并进入'
                  : '进入'}
        </button>
      </form>

      {recovering && (
        <button
          type="button"
          className="mt-3 w-full rounded-lg py-2 text-xs font-medium text-slate-500 transition-colors hover:bg-slate-100 hover:text-slate-800"
          disabled={submitting}
          onClick={() => switchMode('verify')}
        >
          返回密码登录
        </button>
      )}

      <div className="mt-5 flex items-start gap-2 border-t border-slate-100 pt-4 text-[11px] leading-relaxed text-slate-400">
        <Icon name="shield" size={14} className="mt-0.5 text-slate-400" />
        <span>
          密码与找回答案仅以不可逆哈希保存在本机系统安全存储中，不会上传或写入明文配置。
        </span>
      </div>
    </AuthShell>
  );
}

function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <label className="block text-xs font-medium text-slate-600">
      {label}
      {children}
    </label>
  );
}

function AuthShell({ children }: { children: ReactNode }) {
  return (
    <div className="relative flex min-h-screen items-center justify-center overflow-y-auto bg-canvas px-5 py-10">
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-0 overflow-hidden"
      >
        <div className="absolute -left-24 top-[-140px] h-[360px] w-[360px] rounded-full bg-accent-100/70 blur-3xl" />
        <div className="absolute -right-20 bottom-[-120px] h-[320px] w-[320px] rounded-full bg-brand-50 blur-3xl" />
      </div>
      <div className="relative w-full max-w-[440px] animate-fade-in-up rounded-[28px] border border-white/80 bg-white/95 p-7 shadow-lift ring-1 ring-slate-200/60 backdrop-blur">
        {children}
      </div>
    </div>
  );
}

function AuthFrame({
  icon,
  title,
  description,
  tone = 'neutral',
}: {
  icon: 'shieldLock' | 'alert' | 'lock';
  title: string;
  description: string;
  tone?: 'neutral' | 'danger';
}) {
  return (
    <AuthShell>
      <span
        className={
          tone === 'danger'
            ? 'mb-4 flex h-11 w-11 items-center justify-center rounded-2xl bg-rose-50 text-rose-600'
            : 'mb-4 flex h-11 w-11 items-center justify-center rounded-2xl bg-slate-900 text-brand-400'
        }
      >
        <Icon name={icon} size={21} />
      </span>
      <h1 className="text-lg font-semibold text-slate-900">{title}</h1>
      <p className="mt-2 text-xs leading-relaxed text-slate-500">{description}</p>
    </AuthShell>
  );
}
