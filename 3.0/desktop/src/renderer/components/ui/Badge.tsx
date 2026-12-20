import type { ReactNode } from 'react';
import { cn } from '../../utils/format';

export type BadgeTone = 'neutral' | 'success' | 'warning' | 'danger' | 'info' | 'brand';

const TONE_CLASS: Record<BadgeTone, string> = {
  neutral: 'chip-neutral',
  success: 'chip-success',
  warning: 'chip-warning',
  danger: 'chip-danger',
  info: 'chip-info',
  brand: 'chip-brand',
};

interface BadgeProps {
  tone?: BadgeTone;
  children: ReactNode;
  className?: string;
  title?: string;
}

export default function Badge({ tone = 'neutral', children, className, title }: BadgeProps) {
  return (
    <span className={cn('chip', TONE_CLASS[tone], className)} title={title}>
      {children}
    </span>
  );
}

const DOT_CLASS: Record<BadgeTone, string> = {
  neutral: 'bg-slate-400',
  success: 'bg-emerald-500',
  warning: 'bg-amber-500',
  danger: 'bg-rose-500',
  info: 'bg-sky-500',
  brand: 'bg-brand-500',
};

interface StatusDotProps {
  tone?: BadgeTone;
  pulse?: boolean;
  className?: string;
  label?: string;
}

/** 状态圆点：颜色不是唯一信息，调用方需同时给出文字。 */
export function StatusDot({ tone = 'neutral', pulse = false, className, label }: StatusDotProps) {
  return (
    <span
      role={label ? 'img' : undefined}
      aria-label={label}
      aria-hidden={label ? undefined : true}
      className={cn(
        'inline-block h-2 w-2 shrink-0 rounded-full',
        DOT_CLASS[tone],
        pulse && 'animate-soft-pulse',
        className,
      )}
    />
  );
}
