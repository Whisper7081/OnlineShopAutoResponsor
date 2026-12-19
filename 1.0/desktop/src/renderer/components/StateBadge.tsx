import { cn } from '../utils/format';

const LABELS: Record<string, string> = {
  auto: '自动回复',
  paused: '已暂停',
  closed: '已关闭',
};

const CLASSES: Record<string, string> = {
  auto: 'bg-emerald-100 text-emerald-800',
  paused: 'bg-amber-100 text-amber-800',
  closed: 'bg-slate-200 text-slate-700',
};

/** 会话状态徽标：原样展示后端返回的状态，未知取值显示原文 */
export default function StateBadge({ state }: { state: string }) {
  return (
    <span
      className={cn(
        'inline-block rounded px-2 py-0.5 text-xs font-medium',
        CLASSES[state] ?? 'bg-slate-100 text-slate-700',
      )}
    >
      {LABELS[state] ?? state}
    </span>
  );
}
