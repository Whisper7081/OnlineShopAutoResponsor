import { useEffect, useState, type FormEvent } from 'react';
import type { AuthSession, AuthStatus } from '../../shared/config';
import { getDesktopAPI } from '../api/desktop';
import { ipcErrorMessage } from '../api/errors';
import Icon from './ui/Icon';

interface PasswordGateProps {
  onUnlocked(session: AuthSession): void;
}

const MIN_LEN = 6;

/**
 * 设置页密码门（AGENTS.md §11.6）：
 * - 未设密码：引导设置（≥ 6 位 + 二次确认）；
 * - 已设密码：输入验证，区分「密码错误」与「已锁定，请 N 秒后重试」。
 */
export default function PasswordGate({ onUnlocked }: PasswordGateProps) {
  const api = getDesktopAPI();
  const [status, setStatus] = useState<AuthStatus | null>(null);
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [password, setPassword] = useState('');
  const [confirm, setConfirm] = useState('');
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!api) {
      setLoading(false);
      return;
    }
    let active = true;
    void api.auth.getStatus().then((result) => {
      if (!active) return;
      if (result.ok) {
        setStatus(result.data);
      } else {
        setError(ipcErrorMessage(result.code, result.retryAfterSeconds));
      }
      setLoading(false);
    });
    return () => {
      active = false;
    };
  }, [api]);

  if (!api) {
    return (
      <div className="mx-auto mt-16 max-w-md rounded-lg border border-slate-200 bg-white p-6 text-sm text-slate-600">
        设置功能仅在桌面客户端中可用（需访问系统安全存储）。
      </div>
    );
  }

  if (loading) {
    return (
      <div className="mx-auto mt-16 max-w-md rounded-lg border border-slate-200 bg-white p-6 text-sm text-slate-500">
        正在检查安全状态…
      </div>
    );
  }

  const isSetup = status ? !status.hasPassword : false;

  const handleSubmit = async (event: FormEvent<HTMLFormElement>): Promise<void> => {
    event.preventDefault();
    setError(null);

    if (isSetup) {
      if (password.length < MIN_LEN) {
        setError('密码长度不能少于 6 位');
        return;
      }
      if (password !== confirm) {
        setError('两次输入的密码不一致');
        return;
      }
    } else if (!password) {
      setError('请输入管理密码');
      return;
    }

    setSubmitting(true);
    try {
      const result = isSetup ? await api.auth.setup(password) : await api.auth.verify(password);
      setPassword('');
      setConfirm('');
      if (result.ok) {
        onUnlocked(result.data);
      } else {
        setError(ipcErrorMessage(result.code, result.retryAfterSeconds));
      }
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="mx-auto mt-16 w-full max-w-md rounded-2xl border border-slate-200 bg-white p-7 shadow-lift">
      <span className="mb-4 flex h-11 w-11 items-center justify-center rounded-xl bg-slate-900 text-brand-400">
        <Icon name="lock" size={21} />
      </span>
      <h1 className="text-lg font-semibold text-slate-900">
        {isSetup ? '首次使用：设置管理密码' : '验证管理密码'}
      </h1>
      <p className="mt-1 text-xs leading-relaxed text-slate-500">
        {isSetup
          ? '用于保护 LLM API Key、QQ Bot 密钥与服务配置，密码至少 6 位。'
          : '验证通过后将授予 5 分钟临时访问权限，离开设置页自动锁定。'}
      </p>

      {status && status.retryAfterSeconds > 0 && !error && (
        <p role="alert" className="mt-3 rounded-lg bg-rose-50 px-3 py-2 text-xs text-rose-700">
          {`已锁定，请 ${status.retryAfterSeconds} 秒后重试`}
        </p>
      )}
      {error && (
        <p role="alert" className="mt-3 rounded-lg bg-rose-50 px-3 py-2 text-xs text-rose-700">
          {error}
        </p>
      )}

      <form className="mt-4 space-y-3" onSubmit={(e) => void handleSubmit(e)}>
        <label className="block text-xs text-slate-600">
          {isSetup ? '设置管理密码（≥ 6 位）' : '管理密码'}
          <input
            type="password"
            autoComplete={isSetup ? 'new-password' : 'current-password'}
            className="input mt-1"
            value={password}
            disabled={submitting}
            onChange={(e) => setPassword(e.target.value)}
          />
        </label>
        {isSetup && (
          <label className="block text-xs text-slate-600">
            确认管理密码
            <input
              type="password"
              autoComplete="new-password"
              className="input mt-1"
              value={confirm}
              disabled={submitting}
              onChange={(e) => setConfirm(e.target.value)}
            />
          </label>
        )}
        <button type="submit" className="btn btn-primary w-full" disabled={submitting}>
          {submitting ? '验证中…' : isSetup ? '保存密码并进入设置' : '进入设置'}
        </button>
      </form>
      <p className="mt-4 flex items-center gap-1.5 text-[11px] text-slate-400">
        <Icon name="shield" size={13} />
        密码只保存在本机系统安全存储中，不会上传或写入配置文件。
      </p>
    </div>
  );
}
