import { NavLink, Outlet } from 'react-router-dom';
import { useBackendStatus } from '../hooks/useBackendStatus';
import { useBackendStore } from '../stores/backendStore';
import { cn } from '../utils/format';
import BackendBanner from './BackendBanner';
import Toaster from './Toaster';

interface NavGroup {
  title: string;
  items: Array<{ to: string; label: string }>;
}

const NAV_GROUPS: NavGroup[] = [
  {
    title: '日常运营',
    items: [
      { to: '/overview', label: '运营总览' },
      { to: '/sessions', label: '会话监控' },
      { to: '/alerts', label: '告警与捞人' },
      { to: '/learning', label: '档案与总结' },
    ],
  },
  {
    title: '通道与配置',
    items: [
      { to: '/login', label: '登录态管理' },
      { to: '/rules', label: '商品与规则' },
      { to: '/audit', label: '审计日志' },
      { to: '/settings', label: '系统设置' },
    ],
  },
];

export default function Layout() {
  useBackendStatus();
  const backendStatus = useBackendStore((state) => state.status);

  return (
    <div className="flex h-screen">
      <nav className="flex w-48 shrink-0 flex-col justify-between border-r border-slate-200 bg-white p-3">
        <div className="space-y-4">
          <div className="px-2 pt-1 text-sm font-semibold text-slate-800">闲鱼客服助手</div>
          {NAV_GROUPS.map((group) => (
            <div key={group.title} className="space-y-1">
              <div className="px-2 text-xs font-medium text-slate-400">{group.title}</div>
              {group.items.map((item) => (
                <NavLink
                  key={item.to}
                  to={item.to}
                  className={({ isActive }) =>
                    cn(
                      'block rounded-md px-3 py-2 text-sm',
                      isActive ? 'bg-slate-900 text-white' : 'text-slate-700 hover:bg-slate-100',
                    )
                  }
                >
                  {item.label}
                </NavLink>
              ))}
            </div>
          ))}
        </div>

        {backendStatus && (
          <div className="rounded-md bg-slate-50 px-2.5 py-2 text-xs text-slate-500">
            <div className="flex items-center gap-1.5">
              <span
                className={cn(
                  'inline-block h-2 w-2 rounded-full',
                  backendStatus.phase === 'ready'
                    ? 'bg-emerald-500'
                    : backendStatus.phase === 'starting'
                      ? 'bg-sky-500'
                      : 'bg-rose-500',
                )}
              />
              <span>
                {backendStatus.phase === 'ready'
                  ? '本地服务正常'
                  : backendStatus.phase === 'starting'
                    ? '正在启动服务'
                    : '本地服务异常'}
              </span>
            </div>
            <div className="mt-0.5 font-mono text-slate-400">:{backendStatus.port}</div>
          </div>
        )}
      </nav>
      <div className="flex min-w-0 flex-1 flex-col">
        <BackendBanner />
        <main className="min-h-0 flex-1 overflow-auto p-5">
          <Outlet />
        </main>
      </div>
      <Toaster />
    </div>
  );
}
