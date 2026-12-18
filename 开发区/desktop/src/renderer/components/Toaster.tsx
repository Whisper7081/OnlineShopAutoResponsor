import { cn } from '../utils/format';
import { useToastStore, type ToastKind } from '../stores/toastStore';

const KIND_CLASS: Record<ToastKind, string> = {
  success: 'border-emerald-200 bg-emerald-50 text-emerald-800',
  error: 'border-rose-200 bg-rose-50 text-rose-800',
  info: 'border-slate-200 bg-white text-slate-800',
};

export default function Toaster() {
  const toasts = useToastStore((state) => state.toasts);
  const dismiss = useToastStore((state) => state.dismiss);

  return (
    <div className="pointer-events-none fixed bottom-4 right-4 z-50 flex w-80 flex-col gap-2">
      {toasts.map((item) => (
        <div
          key={item.id}
          role={item.kind === 'error' ? 'alert' : 'status'}
          className={cn(
            'pointer-events-auto flex items-start justify-between gap-3 rounded-md border px-3 py-2 text-sm shadow-sm',
            KIND_CLASS[item.kind],
          )}
        >
          <span>{item.text}</span>
          <button
            type="button"
            aria-label="关闭提示"
            className="text-xs opacity-60 hover:opacity-100"
            onClick={() => dismiss(item.id)}
          >
            ✕
          </button>
        </div>
      ))}
    </div>
  );
}
