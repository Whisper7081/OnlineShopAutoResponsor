import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { AuthStatus } from '../../shared/config';
import type { DesktopAPI } from '../../shared/ipc';
import { AuthProvider } from './AuthProvider';

function status(overrides: Partial<AuthStatus> = {}): AuthStatus {
  return {
    hasPassword: true,
    hasRecovery: true,
    recoveryQuestion: '我的第一只宠物叫什么？',
    lockedUntil: null,
    retryAfterSeconds: 0,
    attemptsRemaining: 3,
    lockoutStage: 0,
    trustedDevice: false,
    ...overrides,
  };
}

function createAPI(statusValue: AuthStatus): DesktopAPI {
  return {
    backend: {
      getStatus: vi.fn(),
      restart: vi.fn(),
      openLog: vi.fn(),
      onStatusChange: () => () => undefined,
    },
    auth: {
      getStatus: vi.fn(async () => ({ ok: true as const, data: statusValue })),
      setup: vi.fn(async () => ({
        ok: true as const,
        data: { token: 'tok-setup', expiresAt: null },
      })),
      verify: vi.fn(async () => ({
        ok: true as const,
        data: { token: 'tok-verified', expiresAt: null },
      })),
      autoLogin: vi.fn(async () => ({
        ok: true as const,
        data: { token: 'tok-auto', expiresAt: null },
      })),
      rememberDevice: vi.fn(async () => ({ ok: true as const, data: null })),
      forgetDevice: vi.fn(async () => ({ ok: true as const, data: null })),
      recover: vi.fn(async () => ({
        ok: true as const,
        data: { token: 'tok-recovered', expiresAt: null },
      })),
      setRecovery: vi.fn(async () => ({ ok: true as const, data: null })),
      changePassword: vi.fn(async () => ({ ok: true as const, data: null })),
      logout: vi.fn(async () => ({ ok: true as const, data: null })),
    },
    config: {
      read: vi.fn(),
      save: vi.fn(),
      testQq: vi.fn(),
      fetchProviderModels: vi.fn(),
      setAdapterField: vi.fn(),
    },
    xianyu: { openLogin: vi.fn() },
  };
}

function renderProtected() {
  return render(
    <AuthProvider>
      <div>受保护内容</div>
    </AuthProvider>,
  );
}

describe('AuthProvider 应用级身份验证', () => {
  afterEach(() => {
    delete window.desktopAPI;
    vi.restoreAllMocks();
  });

  it('受信任设备自动登录：不显示密码页，直接进入应用', async () => {
    const api = createAPI(status({ trustedDevice: true }));
    window.desktopAPI = api;
    renderProtected();

    expect(await screen.findByText('受保护内容')).toBeInTheDocument();
    expect(api.auth.autoLogin).toHaveBeenCalledTimes(1);
    expect(screen.queryByLabelText('管理密码')).not.toBeInTheDocument();
    expect(api.auth.verify).not.toHaveBeenCalled();
  });

  it('未记住设备时先验证密码；勾选记住设备后调用 rememberDevice，进入后不再显示密码页', async () => {
    const api = createAPI(status());
    window.desktopAPI = api;
    const user = userEvent.setup();
    renderProtected();

    const input = await screen.findByLabelText('管理密码');
    expect(screen.queryByText('受保护内容')).not.toBeInTheDocument();
    await user.type(input, 'secret123');
    await user.click(screen.getByLabelText(/在此受信任设备上记住登录/));
    await user.click(screen.getByRole('button', { name: '进入' }));

    expect(await screen.findByText('受保护内容')).toBeInTheDocument();
    expect(api.auth.verify).toHaveBeenCalledWith('secret123');
    expect(api.auth.rememberDevice).toHaveBeenCalledWith('tok-verified');
    expect(api.auth.autoLogin).not.toHaveBeenCalled();
    expect(screen.queryByLabelText('管理密码')).not.toBeInTheDocument();
  });

  it('忘记密码时展示预设问题，回答正确后重置密码并进入应用', async () => {
    const api = createAPI(status());
    window.desktopAPI = api;
    const user = userEvent.setup();
    renderProtected();

    await screen.findByLabelText('管理密码');
    await user.click(screen.getByRole('button', { name: '忘记密码？' }));
    expect(screen.getByText('我的第一只宠物叫什么？')).toBeInTheDocument();

    await user.type(screen.getByLabelText('找回答案'), 'Milo');
    await user.type(screen.getByLabelText('新管理密码（至少 6 位）'), 'newpass2');
    await user.type(screen.getByLabelText('确认新密码'), 'newpass2');
    await user.click(screen.getByRole('button', { name: '重置密码并进入' }));

    expect(await screen.findByText('受保护内容')).toBeInTheDocument();
    expect(api.auth.recover).toHaveBeenCalledWith('Milo', 'newpass2');
    expect(api.auth.rememberDevice).not.toHaveBeenCalled();
  });

  it('未设置找回问题时禁用重置按钮并给出指引', async () => {
    const api = createAPI(status({ hasRecovery: false, recoveryQuestion: null }));
    window.desktopAPI = api;
    const user = userEvent.setup();
    renderProtected();

    await screen.findByLabelText('管理密码');
    await user.click(screen.getByRole('button', { name: '忘记密码？' }));
    expect(screen.getByText('尚未设置找回问题')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '重置密码并进入' })).toBeDisabled();
  });

  it('错误次数提示来自验证结果，达到上限后展示锁定倒计时', async () => {
    const api = createAPI(status());
    vi.mocked(api.auth.verify)
      .mockResolvedValueOnce({ ok: false, code: 'invalid_password', attemptsRemaining: 2 })
      .mockResolvedValueOnce({ ok: false, code: 'locked', retryAfterSeconds: 300 });
    window.desktopAPI = api;
    const user = userEvent.setup();
    renderProtected();

    const input = await screen.findByLabelText('管理密码');
    await user.type(input, 'wrong');
    await user.click(screen.getByRole('button', { name: '进入' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('密码错误，还可尝试 2 次');

    await user.type(input, 'wrong');
    await user.click(screen.getByRole('button', { name: '进入' }));
    await waitFor(() => {
      expect(screen.getByRole('alert')).toHaveTextContent('已锁定');
    });
    expect(screen.getByRole('button', { name: /已锁定 05:00/ })).toBeDisabled();
  });
});
