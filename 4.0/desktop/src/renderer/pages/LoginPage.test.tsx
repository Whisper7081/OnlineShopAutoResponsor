import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { syncConversations } from '../api/sessions';
import * as xianyuApi from '../api/xianyu';
import Toaster from '../components/Toaster';
import { useToastStore } from '../stores/toastStore';
import LoginPage from './LoginPage';

vi.mock('../api/xianyu');
vi.mock('../api/sessions');
vi.mock('../auth/AuthProvider', () => ({ useAuth: () => ({ session: { token: 'test' } }) }));

function renderPage() {
  return render(
    <>
      <LoginPage />
      <Toaster />
    </>,
  );
}

describe('LoginPage', () => {
  beforeEach(() => {
    useToastStore.setState({ toasts: [] });
    vi.mocked(xianyuApi.getXianyuStatus).mockResolvedValue({
      backend: 'mock',
      connected: true,
      cookie_configured: false,
      unb_masked: null,
      auth_detail: '尚未配置 Cookie',
    });
  });

  it('展示通道状态、保存时间与预计过期时间，未配置时登出按钮禁用', async () => {
    renderPage();
    expect(await screen.findByText('mock')).toBeInTheDocument();
    expect(screen.getByText('未配置')).toBeInTheDocument();
    expect(screen.getByText(/Cookie 保存时间/)).toHaveTextContent('未记录');
    expect(screen.getByText(/预计过期时间/)).toHaveTextContent('未记录');
    expect(screen.getByRole('button', { name: '主动登出' })).toBeDisabled();
  });

  it('已配置时展示保存/过期时间，主动登出需二次确认后调用接口并刷新', async () => {
    vi.mocked(xianyuApi.getXianyuStatus)
      .mockResolvedValueOnce({
        backend: 'pyxianyu',
        connected: true,
        cookie_configured: true,
        unb_masked: '123***89',
        auth_detail: '已配置',
        saved_at: '2026-12-15T10:00:00+00:00',
        expires_at: '2026-12-16T10:00:00+00:00',
      })
      .mockResolvedValueOnce({
        backend: 'pyxianyu',
        connected: false,
        cookie_configured: false,
        unb_masked: null,
        auth_detail: '尚未配置闲鱼 Cookie',
      });
    vi.mocked(xianyuApi.logoutXianyu).mockResolvedValue({
      ok: true,
      message: '已登出并删除本机保存的 Cookie',
      disconnected: true,
    });

    renderPage();
    const button = await screen.findByRole('button', { name: '主动登出' });
    expect(button).toBeEnabled();
    expect(screen.getByText(/Cookie 保存时间/)).not.toHaveTextContent('未记录');
    expect(screen.getByText(/预计过期时间/)).not.toHaveTextContent('未记录');

    await userEvent.click(button);
    expect(xianyuApi.logoutXianyu).not.toHaveBeenCalled();
    const dialog = screen.getByRole('dialog');
    await userEvent.click(within(dialog).getByRole('button', { name: '确认登出' }));

    expect(xianyuApi.logoutXianyu).toHaveBeenCalledTimes(1);
    expect((await screen.findAllByText(/已登出并删除本机保存的 Cookie/)).length).toBeGreaterThan(0);
    expect(xianyuApi.getXianyuStatus).toHaveBeenCalledTimes(2);
  });

  it('显示后台同步结果，单独重试未完成的会话', async () => {
    const base = {
      backend: 'pyxianyu',
      connected: true,
      cookie_configured: true,
      unb_masked: null,
      auth_detail: '',
    };
    vi.mocked(xianyuApi.getXianyuStatus)
      .mockResolvedValueOnce({
        ...base,
        sync: {
          items: { state: 'ok', count: 2, detail: '', finished_at: null },
          conversations: {
            state: 'partial',
            count: 5,
            failed: 1,
            detail: '1 个会话未同步，请重试',
            finished_at: null,
          },
        },
      })
      .mockResolvedValue({
        ...base,
        sync: { conversations: { state: 'ok', count: 1, detail: '', finished_at: null } },
      });
    vi.mocked(syncConversations).mockResolvedValue({ count: 1 });
    renderPage();
    expect(await screen.findByText('已保存 2 件')).toBeInTheDocument();
    expect(screen.getByText('1 个会话未同步，请重试')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: '重试历史消息同步' }));
    expect(syncConversations).toHaveBeenCalledTimes(1);
    expect(await screen.findByText('新增 1 条')).toBeInTheDocument();
    expect(screen.queryByText('部分完成')).toBeNull();
  });

  it('渲染进程不提供凭据输入框', async () => {
    renderPage();
    await screen.findByText('mock');
    expect(screen.queryByLabelText(/浏览器 Cookie/)).not.toBeInTheDocument();
  });

  it('桌面端支持点击内置扫码登录按钮自动抓取并刷新状态', async () => {
    const openLogin = vi.fn(async () => ({
      ok: true as const,
      data: {
        ok: true,
        unb_masked: '999***01',
        message: '校验通过',
        channel_reconnected: true,
      },
    }));
    const restart = vi.fn().mockResolvedValue({ ok: true, data: { phase: 'ready' } });
    const setAdapterField = vi.fn().mockResolvedValue({ ok: true, data: { ok: true } });
    vi.mocked(xianyuApi.getXianyuStatus)
      .mockResolvedValueOnce({
        backend: 'mock',
        connected: true,
        cookie_configured: false,
        unb_masked: null,
        auth_detail: '',
      })
      .mockResolvedValueOnce({
        backend: 'mock',
        connected: true,
        cookie_configured: true,
        unb_masked: '***',
        auth_detail: '',
      })
      .mockResolvedValueOnce({
        backend: 'pyxianyu',
        connected: true,
        cookie_configured: true,
        unb_masked: '***',
        auth_detail: '',
      });
    window.desktopAPI = {
      backend: {
        getStatus: vi.fn(),
        restart,
        openLog: vi.fn(),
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
        setAdapterField,
      },
      xianyu: { openLogin },
    };

    try {
      renderPage();
      await userEvent.click(
        await screen.findByRole('button', { name: '打开闲鱼扫码登录（自动抓取）' }),
      );
      expect(openLogin).toHaveBeenCalledTimes(1);
      expect(restart).not.toHaveBeenCalled();
      await userEvent.click(
        await screen.findByRole('button', { name: '切换到真实闲鱼并重启后端' }),
      );
      expect(setAdapterField).toHaveBeenCalledWith(
        'test',
        'xianyu_default',
        'XIANYU_BACKEND',
        'pyxianyu',
      );
      expect(restart).toHaveBeenCalledTimes(1);
      expect(await screen.findByText('pyxianyu')).toBeInTheDocument();
      expect((await screen.findAllByText(/校验通过/)).length).toBeGreaterThan(0);
    } finally {
      delete window.desktopAPI;
    }
  });
});
