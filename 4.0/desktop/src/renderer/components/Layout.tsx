import { useEffect } from 'react';
import { Link, NavLink, Outlet, useLocation } from 'react-router-dom';
import type { BackendStatus } from '../../shared/ipc';
import { useBackendStatus } from '../hooks/useBackendStatus';
import { useBackendStore } from '../stores/backendStore';
import { cn } from '../utils/format';
import BackendBanner from './BackendBanner';
import Toaster from './Toaster';
import Icon, { type IconName } from './ui/Icon';
import { StatusDot } from './ui/Badge';

interface NavGroup {
  title: string;
  items: Array<{ to: string; label: string; icon: IconName }>;
}

const NAV_GROUPS: NavGroup[] = [
  {
    title: '日常运营',
    items: [
      { to: '/overview', label: '运营总览', icon: 'overview' },
      { to: '/agent', label: 'Agent 工作台', icon: 'spark' },
      { to: '/sessions', label: '会话监控', icon: 'chat' },
      { to: '/alerts', label: '告警与捞人', icon: 'bell' },
      { to: '/learning', label: '档案与总结', icon: 'library' },
    ],
  },
  {
    title: '通道与配置',
    items: [
      { to: '/login', label: '登录态管理', icon: 'key' },
      { to: '/rules', label: '商品与规则', icon: 'tag' },
      { to: '/audit', label: '审计日志', icon: 'shield' },
      { to: '/settings', label: '系统设置', icon: 'sliders' },
    ],
  },
];

const PAGE_TITLES: Record<string, string> = Object.fromEntries(
  NAV_GROUPS.flatMap((group) => group.items.map((item) => [item.to, item.label])),
);

const APP_TITLE = '闲鱼客服助手';

function describeBackend(status: BackendStatus | null): {
  tone: 'neutral' | 'success' | 'warning' | 'danger' | 'info';
  label: string;
  detail: string;
  pulse: boolean;
} {
  if (!status) {
    return {
      tone: 'neutral',
      label: '桌面模式未连接',
      detail: '浏览器预览或主进程尚未就绪',
      pulse: false,
    };
  }
  switch (status.phase) {
    case 'ready':
      return {
        tone: 'success',
        label: '本地服务正常',
        detail: `127.0.0.1:${status.port}`,
        pulse: false,
      };
    case 'starting':
      return { tone: 'info', label: '正在启动服务', detail: `端口 ${status.port}`, pulse: true };
    case 'failed':
    case 'crashed':
      return { tone: 'danger', label: '本地服务异常', detail: status.message, pulse: false };
    default:
      return {
        tone: 'neutral',
        label: '本地服务已停止',
        detail: `端口 ${status.port}`,
        pulse: false,
      };
  }
}

export default function Layout() {
  useBackendStatus();
  const backendStatus = useBackendStore((state) => state.status);
  const location = useLocation();
  const service = describeBackend(backendStatus);

  useEffect(() => {
    const title = PAGE_TITLES[location.pathname];
    document.title = title ? `${title} · ${APP_TITLE}` : APP_TITLE;
  }, [location.pathname]);

  return (
    <div className="flex h-screen overflow-hidden bg-canvas">
      <button
        type="button"
        onClick={() => {
          const main = document.getElementById('main-content');
          main?.focus();
          main?.scrollIntoView({ block: 'start' });
        }}
        className="sr-only focus:not-sr-only focus:absolute focus:left-3 focus:top-3 focus:z-50 focus:rounded-md focus:bg-white focus:px-3 focus:py-2 focus:text-sm focus:shadow-lift"
      >
        跳到主要内容
      </button>

      <aside className="flex w-60 shrink-0 flex-col border-r border-slate-200/80 bg-white">
        <div className="flex items-center gap-3 px-5 pb-4 pt-6">
          <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-gradient-to-br from-accent-500 to-accent-700 text-white shadow-sm ring-1 ring-inset ring-white/20">
            <Icon name="chat" size={18} strokeWidth={1.9} />
          </span>
          <div className="min-w-0">
            <div className="truncate text-sm font-semibold tracking-tight text-ink">
              {APP_TITLE}
            </div>
            <div className="flex items-center gap-1.5 text-[11px] text-slate-400">
              <span>本地运营台</span>
              <span className="inline-block h-1 w-1 rounded-full bg-brand-400" aria-hidden="true" />
              <span className="font-medium text-brand-600">3.0</span>
            </div>
          </div>
        </div>

        <nav className="min-h-0 flex-1 overflow-y-auto px-3 pb-4" aria-label="主导航">
          {NAV_GROUPS.map((group) => (
            <div key={group.title} className="mb-4 last:mb-0">
              <div className="px-2.5 pb-1.5 pt-2 text-[11px] font-medium text-slate-400">
                {group.title}
              </div>
              <div className="space-y-1">
                {group.items.map((item) => (
                  <NavLink key={item.to} to={item.to} className="nav-item">
                    <Icon
                      name={item.icon}
                      size={17}
                      className="nav-icon text-slate-400 transition-colors"
                    />
                    <span className="truncate">{item.label}</span>
                  </NavLink>
                ))}
              </div>
            </div>
          ))}
        </nav>

        <div className="border-t border-slate-100 p-3">
          <Link
            to="/settings"
            className="block rounded-lg border border-slate-200 bg-slate-50/80 px-3 py-2.5 transition-colors hover:border-slate-300 hover:bg-slate-50"
            aria-label="查看本地服务状态与系统设置"
          >
            <div className="flex items-center gap-2">
              <StatusDot tone={service.tone} pulse={service.pulse} />
              <span className="truncate text-xs font-medium text-slate-700">{service.label}</span>
              <Icon name="chevronRight" size={13} className="ml-auto text-slate-400" />
            </div>
            <div
              className={cn(
                'mt-1 truncate pl-4 text-[11px]',
                service.tone === 'danger' ? 'text-rose-600' : 'text-slate-400',
              )}
            >
              {service.detail}
            </div>
          </Link>
        </div>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <BackendBanner />
        <main
          id="main-content"
          tabIndex={-1}
          className="min-h-0 flex-1 overflow-auto px-7 py-6 focus:outline-none"
        >
          <Outlet />
        </main>
      </div>

      <Toaster />
    </div>
  );
}
