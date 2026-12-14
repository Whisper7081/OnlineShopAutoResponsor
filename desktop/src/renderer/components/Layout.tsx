import { NavLink, Outlet } from 'react-router-dom';
import { useBackendStatus } from '../hooks/useBackendStatus';
import { cn } from '../utils/format';
import BackendBanner from './BackendBanner';
import Toaster from './Toaster';

const NAV_ITEMS = [
  { to: '/sessions', label: '会话监控' },
  { to: '/audit', label: '审计日志' },
  { to: '/settings', label: '系统设置' },
];

export default function Layout() {
  useBackendStatus();

  return (
    <div className="flex h-screen">
      <nav className="flex w-44 shrink-0 flex-col gap-1 border-r border-slate-200 bg-white p-3">
        <div className="mb-3 px-2 text-sm font-semibold text-slate-500">闲鱼客服助手</div>
        {NAV_ITEMS.map((item) => (
          <NavLink
            key={item.to}
            to={item.to}
            className={({ isActive }) =>
              cn(
                'rounded-md px-3 py-2 text-sm',
                isActive ? 'bg-slate-900 text-white' : 'text-slate-700 hover:bg-slate-100',
              )
            }
          >
            {item.label}
          </NavLink>
        ))}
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
