import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import * as xianyuApi from '../api/xianyu';
import Toaster from '../components/Toaster';
import { useToastStore } from '../stores/toastStore';
import LoginPage from './LoginPage';

vi.mock('../api/xianyu');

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

  it('展示通道状态与待实现项标注', async () => {
    renderPage();
    expect(await screen.findByText('mock')).toBeInTheDocument();
    expect(screen.getByText('未配置')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '主动登出（后端待实现）' })).toBeDisabled();
  });

  it('提交 Cookie 需二次确认，提交后立即清空输入框并刷新状态', async () => {
    vi.mocked(xianyuApi.submitXianyuLogin).mockResolvedValue({
      ok: true,
      unb_masked: '123***89',
      message: '校验通过',
      channel_reconnected: true,
    });
    vi.mocked(xianyuApi.getXianyuStatus)
      .mockResolvedValueOnce({
        backend: 'pyxianyu',
        connected: false,
        cookie_configured: false,
        unb_masked: null,
        auth_detail: '',
      })
      .mockResolvedValueOnce({
        backend: 'pyxianyu',
        connected: true,
        cookie_configured: true,
        unb_masked: '123***89',
        auth_detail: '已配置',
      });

    renderPage();
    const input = await screen.findByLabelText(/浏览器 Cookie/);
    await userEvent.type(input, 'unb=123456789; _m_h5_tk=abc');
    await userEvent.click(screen.getByRole('button', { name: '校验并保存 Cookie' }));
    expect(xianyuApi.submitXianyuLogin).not.toHaveBeenCalled();

    const dialog = screen.getByRole('dialog');
    await userEvent.click(within(dialog).getByRole('button', { name: '确认提交' }));

    expect(xianyuApi.submitXianyuLogin).toHaveBeenCalledWith('unb=123456789; _m_h5_tk=abc');
    expect(await screen.findByText('123***89')).toBeInTheDocument();
    expect(input).toHaveValue('');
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
    window.desktopAPI = {
      backend: {
        getStatus: vi.fn(),
        restart: vi.fn(),
        openLog: vi.fn(),
        onStatusChange: () => () => undefined,
      },
      auth: {
        getStatus: vi.fn(),
        setup: vi.fn(),
        verify: vi.fn(),
        changePassword: vi.fn(),
        logout: vi.fn(),
      },
      config: {
        read: vi.fn(),
        save: vi.fn(),
        testQq: vi.fn(),
      },
      xianyu: { openLogin },
    };

    try {
      renderPage();
      await userEvent.click(
        await screen.findByRole('button', { name: '打开闲鱼扫码登录（自动抓取）' }),
      );
      expect(openLogin).toHaveBeenCalledTimes(1);
      expect((await screen.findAllByText(/校验通过/)).length).toBeGreaterThan(0);
    } finally {
      delete window.desktopAPI;
    }
  });
});
