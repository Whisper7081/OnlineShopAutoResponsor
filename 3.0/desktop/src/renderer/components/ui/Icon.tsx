import type { ReactNode } from 'react';
import { cn } from '../../utils/format';

/** 统一线性图标（24 栅格、1.7 描边），避免 emoji 与图标库依赖。 */
const PATHS = {
  overview: (
    <>
      <rect x="3.5" y="3.5" width="7" height="7" rx="1.5" />
      <rect x="13.5" y="3.5" width="7" height="7" rx="1.5" />
      <rect x="3.5" y="13.5" width="7" height="7" rx="1.5" />
      <rect x="13.5" y="13.5" width="7" height="7" rx="1.5" />
    </>
  ),
  chat: (
    <>
      <path d="M4 6.5A2.5 2.5 0 0 1 6.5 4h11A2.5 2.5 0 0 1 20 6.5v7a2.5 2.5 0 0 1-2.5 2.5H11l-4.5 3.5V16H6.5A2.5 2.5 0 0 1 4 13.5z" />
      <path d="M8.5 8.5h7M8.5 11.5h4" />
    </>
  ),
  bell: (
    <>
      <path d="M18 9a6 6 0 1 0-12 0c0 5.5-2.5 6.5-2.5 8h17c0-1.5-2.5-2.5-2.5-8" />
      <path d="M9.8 20.5h4.4" />
    </>
  ),
  library: (
    <>
      <path d="M6.5 3.5h11a1 1 0 0 1 1 1v16L12 16.3l-6.5 4.2v-16a1 1 0 0 1 1-1z" />
      <path d="M9 7.5h6" />
    </>
  ),
  key: (
    <>
      <circle cx="15.5" cy="8.5" r="4" />
      <path d="m12.7 11.3-9.2 9.2M5.8 16.8l2 2M8.3 14.3l2 2" />
    </>
  ),
  tag: (
    <>
      <path d="M20.5 13.3 13.3 20.5a1.8 1.8 0 0 1-2.5 0L3.5 13.2V3.5h9.7l7.3 7.3a1.8 1.8 0 0 1 0 2.5z" />
      <circle cx="8" cy="8" r="1.2" />
    </>
  ),
  shield: (
    <>
      <path d="M12 3.5 19.5 6v5.6c0 4.6-3.2 7.7-7.5 9-4.3-1.3-7.5-4.4-7.5-9V6z" />
      <path d="m9 12 2 2 4-4" />
    </>
  ),
  sliders: (
    <>
      <path d="M4 7h8M17 7h3M4 17h3M11 17h9" />
      <circle cx="14.5" cy="7" r="2.2" />
      <circle cx="8.5" cy="17" r="2.2" />
    </>
  ),
  refresh: (
    <>
      <path d="M19.5 12a7.5 7.5 0 1 1-2.2-5.3" />
      <path d="M19.5 3.5v4h-4" />
    </>
  ),
  search: (
    <>
      <circle cx="11" cy="11" r="6.5" />
      <path d="m15.8 15.8 4.7 4.7" />
    </>
  ),
  close: <path d="M6 6l12 12M18 6 6 18" />,
  check: <path d="m5 12.5 4.5 4.5L19 7" />,
  alert: (
    <>
      <path d="M12 4 21 20H3z" />
      <path d="M12 10v4" />
      <path d="M12 17.2h.01" />
    </>
  ),
  chevronRight: <path d="m9 5 7 7-7 7" />,
  chevronDown: <path d="m6 9 6 6 6-6" />,
  users: (
    <>
      <circle cx="9" cy="8" r="3.2" />
      <path d="M3.5 20c0-3 2.5-5 5.5-5s5.5 2 5.5 5" />
      <path d="M16 5.2a3.2 3.2 0 0 1 0 6.1M17.5 15.2c2 .6 3.5 2.3 3.5 4.8" />
    </>
  ),
  activity: <path d="M3 12h4l2.5-7 4.5 14 2.5-7h5" />,
  image: (
    <>
      <rect x="3.5" y="4.5" width="17" height="15" rx="2" />
      <circle cx="8.5" cy="9.5" r="1.5" />
      <path d="m4.5 17 5-5 4 4 2.5-2.5 3.5 3.5" />
    </>
  ),
  trash: (
    <>
      <path d="M4 7h16M9 7V5a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2" />
      <path d="m6.5 7 .8 12a2 2 0 0 0 2 1.9h5.4a2 2 0 0 0 2-1.9l.8-12" />
      <path d="M10 11v6M14 11v6" />
    </>
  ),
  external: (
    <>
      <path d="M14 4h6v6M20 4l-9 9" />
      <path d="M18 14v4a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h4" />
    </>
  ),
  lock: (
    <>
      <rect x="5" y="11" width="14" height="9" rx="2" />
      <path d="M8 11V8a4 4 0 0 1 8 0v3" />
    </>
  ),
  play: <path d="m8 5 11 7-11 7z" />,
  pause: <path d="M8.5 5v14M15.5 5v14" />,
  arrowRight: (
    <>
      <path d="M4 12h15" />
      <path d="m13 6 6 6-6 6" />
    </>
  ),
  spark: (
    <>
      <path d="M12 3.2 13.9 8.6a2 2 0 0 0 1.2 1.2L20.5 11.7l-5.4 1.9a2 2 0 0 0-1.2 1.2L12 20.2l-1.9-5.4a2 2 0 0 0-1.2-1.2L3.5 11.7l5.4-1.9a2 2 0 0 0 1.2-1.2z" />
      <path d="M19 3.5v3M17.5 5h3" />
    </>
  ),
  qq: (
    <>
      <rect x="4.5" y="7" width="15" height="12" rx="4.5" />
      <path d="M12 7V3.5M9.5 3.5h5" />
      <circle cx="9.2" cy="12.5" r="1.2" />
      <circle cx="14.8" cy="12.5" r="1.2" />
      <path d="M9.8 16h4.4" />
    </>
  ),
  wecom: (
    <>
      <rect x="4" y="4.5" width="10.5" height="15" rx="2" />
      <path d="M14.5 9.5H18a2 2 0 0 1 2 2v8H14.5" />
      <path d="M7.5 8.5h3.5M7.5 12h3.5M7.5 15.5h2" />
    </>
  ),
  wechat: (
    <>
      <path d="M3.5 10.5c0-3.3 3.1-6 7-6s7 2.7 7 6-3.1 6-7 6c-.8 0-1.6-.1-2.3-.3L5 17.5l.7-2.6c-1.4-1.1-2.2-2.7-2.2-4.4z" />
      <path d="M14.5 16.5c.7.2 1.4.3 2.1.3l2.6 1.2-.5-2.1c1.1-.8 1.8-2 1.8-3.4 0-2.1-1.6-3.9-3.9-4.5" />
      <circle cx="8.2" cy="10.2" r=".8" />
      <circle cx="12.8" cy="10.2" r=".8" />
    </>
  ),
  shieldLock: (
    <>
      <path d="M12 3.5 19.5 6v5.6c0 4.6-3.2 7.7-7.5 9-4.3-1.3-7.5-4.4-7.5-9V6z" />
      <rect x="9" y="11" width="6" height="4.5" rx="1" />
      <path d="M10.2 11V9.6a1.8 1.8 0 0 1 3.6 0V11" />
    </>
  ),
  logout: (
    <>
      <path d="M15 4h3a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2h-3" />
      <path d="m10 8-4 4 4 4M6 12h9" />
    </>
  ),
  plus: <path d="M12 5v14M5 12h14" />,
  clock: (
    <>
      <circle cx="12" cy="12" r="8.5" />
      <path d="M12 7.5V12l3 2" />
    </>
  ),
  database: (
    <>
      <ellipse cx="12" cy="6" rx="7.5" ry="2.8" />
      <path d="M4.5 6v12c0 1.5 3.4 2.8 7.5 2.8s7.5-1.3 7.5-2.8V6" />
      <path d="M4.5 12c0 1.5 3.4 2.8 7.5 2.8s7.5-1.3 7.5-2.8" />
    </>
  ),
} satisfies Record<string, ReactNode>;

export type IconName = keyof typeof PATHS;

interface IconProps {
  name: IconName;
  size?: number;
  className?: string;
  strokeWidth?: number;
  /** 有语义时传标题；纯装饰不传，自动 aria-hidden */
  title?: string;
}

export default function Icon({ name, size = 18, className, strokeWidth = 1.7, title }: IconProps) {
  return (
    <svg
      viewBox="0 0 24 24"
      width={size}
      height={size}
      fill="none"
      stroke="currentColor"
      strokeWidth={strokeWidth}
      strokeLinecap="round"
      strokeLinejoin="round"
      className={cn('shrink-0', className)}
      role={title ? 'img' : undefined}
      aria-hidden={title ? undefined : true}
      focusable="false"
    >
      {title && <title>{title}</title>}
      {PATHS[name]}
    </svg>
  );
}
