import type { ReactNode } from 'react';
import { cn } from '../../utils/format';
import Icon, { type IconName } from './Icon';

interface EmptyStateProps {
  title: string;
  description?: ReactNode;
  icon?: IconName;
  action?: ReactNode;
  className?: string;
}

/** 空状态：说明为什么为空，并给出下一步动作，避免只剩一行灰字。 */
export default function EmptyState({
  title,
  description,
  icon = 'database',
  action,
  className,
}: EmptyStateProps) {
  return (
    <div className={cn('empty-state', className)}>
      <span className="flex h-10 w-10 items-center justify-center rounded-full bg-slate-100 text-slate-400">
        <Icon name={icon} size={20} />
      </span>
      <p className="text-sm font-medium text-slate-700">{title}</p>
      {description && (
        <p className="max-w-md text-xs leading-relaxed text-slate-500">{description}</p>
      )}
      {action && <div className="mt-1">{action}</div>}
    </div>
  );
}
