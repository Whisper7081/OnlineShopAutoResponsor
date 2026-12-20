import { cn } from '../utils/format';
import { useToastStore, type ToastKind } from '../stores/toastStore';
import Icon, { type IconName } from './ui/Icon';

const KIND_CLASS: Record<ToastKind, string> = {
  success: 'border-emerald-200 bg-white text-emerald-900',
  error: 'border-rose-200 bg-white text-rose-900',
  info: 'border-slate-200 bg-white text-slate-800',
};

const KIND_ICON: Record<ToastKind, IconName> = {
  success: 'check',
  error: 'alert',
  info: 'bell',
};

const ICON_CLASS: Record<ToastKind, string> = {
  success: 'bg-emerald-50 text-emerald-600',
  error: 'bg-rose-50 text-rose-600',
  info: 'bg-slate-100 text-slate-500',
};

export default function Toaster() {
  const toasts = useToastStore((state) => state.toasts);
  const dismiss = useToastStore((state) => state.dismiss);

  return (
    <div
      className="pointer-events-none fixed bottom-4 right-4 z-50 flex w-80 flex-col gap-2"
      aria-live="polite"
    >
      {toasts.map((item) => (
        <div
          key={item.id}
          role={item.kind === 'error' ? 'alert' : 'status'}
          className={cn(
            'pointer-events-auto flex animate-fade-in-up items-start gap-2.5 rounded-xl border px-3 py-2.5 text-sm shadow-lift',
            KIND_CLASS[item.kind],
          )}
        >
          <span
            className={cn(
              'mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full',
              ICON_CLASS[item.kind],
            )}
          >
            <Icon name={KIND_ICON[item.kind]} size={12} strokeWidth={2} />
          </span>
          <span className="min-w-0 flex-1 leading-relaxed">{item.text}</span>
          <button
            type="button"
            aria-label="关闭提示"
            className="shrink-0 rounded p-0.5 text-slate-400 transition-colors hover:bg-slate-100 hover:text-slate-700"
            onClick={() => dismiss(item.id)}
          >
            <Icon name="close" size={13} />
          </button>
        </div>
      ))}
    </div>
  );
}
