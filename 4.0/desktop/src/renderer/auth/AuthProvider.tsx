import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from 'react';
import type { AuthSession, AuthStatus } from '../../shared/config';
import { getDesktopAPI } from '../api/desktop';
import { ipcErrorMessage } from '../api/errors';
import PasswordGate from '../components/PasswordGate';

interface AuthContextValue {
  session: AuthSession | null;
  status: AuthStatus | null;
  refreshStatus: () => Promise<AuthStatus | null>;
  /** 锁定整个应用：注销当前会话并回到身份验证页 */
  lock: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function useAuth(): AuthContextValue {
  const value = useContext(AuthContext);
  if (!value) throw new Error('useAuth 必须在 AuthProvider 内使用');
  return value;
}

/**
 * 应用级身份验证：打开软件即验证密码；验证通过后在本次运行期间持续有效，
 * 不因切换页面、进入设置或窗口失焦而重复验证。session token 只存在于 React state。
 */
export function AuthProvider({ children }: { children: ReactNode }) {
  const api = getDesktopAPI();
  const [session, setSession] = useState<AuthSession | null>(null);
  const [status, setStatus] = useState<AuthStatus | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);

  const refreshStatus = useCallback(async (): Promise<AuthStatus | null> => {
    if (!api) return null;
    const result = await api.auth.getStatus();
    if (result.ok) {
      setStatus(result.data);
      setLoadError(null);
      return result.data;
    }
    setLoadError(ipcErrorMessage(result.code, result.retryAfterSeconds));
    return null;
  }, [api]);

  useEffect(() => {
    if (!api) {
      setLoading(false);
      return;
    }
    let active = true;
    void (async () => {
      const statusResult = await api.auth.getStatus();
      if (!active) return;
      if (!statusResult.ok) {
        setLoadError(ipcErrorMessage(statusResult.code, statusResult.retryAfterSeconds));
        setLoading(false);
        return;
      }
      setStatus(statusResult.data);
      // 受信任设备：上次已勾选“记住此设备”，本次打开自动登录
      if (
        statusResult.data.hasPassword &&
        statusResult.data.trustedDevice &&
        statusResult.data.retryAfterSeconds === 0
      ) {
        const auto = await api.auth.autoLogin();
        if (!active) return;
        if (auto.ok) {
          setSession(auto.data);
        }
      }
      setLoading(false);
    })();
    return () => {
      active = false;
    };
  }, [api]);

  const handleUnlocked = useCallback(
    (next: AuthSession) => {
      setSession(next);
      void refreshStatus();
    },
    [refreshStatus],
  );

  const lock = useCallback(async (): Promise<void> => {
    if (!api) {
      setSession(null);
      return;
    }
    const token = session?.token;
    if (token) await api.auth.logout(token);
    setSession(null);
    await refreshStatus();
  }, [api, session, refreshStatus]);

  const value = useMemo<AuthContextValue>(
    () => ({ session, status, refreshStatus, lock }),
    [session, status, refreshStatus, lock],
  );

  if (loading) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-canvas">
        <div className="flex items-center gap-3 text-sm text-slate-500">
          <span
            aria-hidden="true"
            className="h-4 w-4 animate-spin rounded-full border-2 border-accent-500 border-t-transparent"
          />
          正在检查身份验证状态…
        </div>
      </div>
    );
  }

  if (!session) {
    return (
      <AuthContext.Provider value={value}>
        <PasswordGate
          status={status}
          loading={false}
          loadError={loadError}
          refreshStatus={refreshStatus}
          onUnlocked={handleUnlocked}
        />
      </AuthContext.Provider>
    );
  }

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}
