import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { BackendStatus, DesktopAPI } from '../../shared/ipc';
import { useBackendStore } from '../stores/backendStore';
import { useToastStore } from '../stores/toastStore';
import BackendBanner from './BackendBanner';
import Toaster from './Toaster';

function status(overrides: Partial<BackendStatus>): BackendStatus {
  return {
    phase: 'failed',
    mode: 'managed',
    port: 10086,
    message: '本地服务启动失败，请查看后端日志',
    exitCode: 1,
    updatedAt: '2026-12-14T10:00:00Z',
    ...overrides,
  };
}

describe('BackendBanner', () => {
  const restart = vi.fn<DesktopAPI['backend']['restart']>();
  const openLog = vi.fn<DesktopAPI['backend']['openLog']>();

  beforeEach(() => {
    useToastStore.setState({ toasts: [] });
    window.desktopAPI = {
      backend: {
        getStatus: vi.fn(),
        restart,
        openLog,
        onStatusChange: () => () => undefined,
      },
      auth: {
        getStatus: vi.fn(),
        setup: vi.fn(),
        verify: vi.fn(),
        autoLogin: vi.fn(),
        rememberDevice: vi.fn(),
        forgetDevice: vi.fn(),
        recover: vi.fn(),
        setRecovery: vi.fn(),
        changePassword: vi.fn(),
        logout: vi.fn(),
      },
      config: {
        read: vi.fn(),
        save: vi.fn(),
        testQq: vi.fn(),
        fetchProviderModels: vi.fn(),
        setAdapterField: vi.fn(),
      },
      xianyu: {
        openLogin: vi.fn(),
      },
    };
  });

  afterEach(() => {
    delete window.desktopAPI;
    restart.mockReset();
    openLog.mockReset();
  });

  it('就绪时不显示', () => {
    useBackendStore.setState({ status: status({ phase: 'ready', message: 'ok' }) });
    const { container } = render(<BackendBanner />);
    expect(container).toBeEmptyDOMElement();
  });

  it('启动中只显示提示，不显示重启按钮', () => {
    useBackendStore.setState({ status: status({ phase: 'starting', message: '正在启动本地服务…' }) });
    render(<BackendBanner />);
    expect(screen.getByText('正在启动本地服务…')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: '重启后端' })).not.toBeInTheDocument();
  });

  it('失败时提示无法连接并可重启', async () => {
    useBackendStore.setState({ status: status({}) });
    restart.mockResolvedValue({ ok: true, data: status({ phase: 'ready', message: 'ok' }) });
    render(
      <>
        <BackendBanner />
        <Toaster />
      </>,
    );
    expect(screen.getByText(/无法连接本地服务/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: '重启后端' }));
    expect(restart).toHaveBeenCalledTimes(1);
    expect(await screen.findByText('本地服务已就绪')).toBeInTheDocument();
  });

  it('日志不可用时提示可读文案', async () => {
    useBackendStore.setState({ status: status({ phase: 'crashed' }) });
    openLog.mockResolvedValue({ ok: false, code: 'log_unavailable' });
    render(
      <>
        <BackendBanner />
        <Toaster />
      </>,
    );
    await userEvent.click(screen.getByRole('button', { name: '查看日志' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('暂无后端日志可打开');
  });
});
