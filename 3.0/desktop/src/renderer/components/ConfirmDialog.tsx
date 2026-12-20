import { useEffect, type ReactNode } from 'react';
import Button from './ui/Button';

interface ConfirmDialogProps {
  open: boolean;
  title: string;
  children: ReactNode;
  confirmLabel: string;
  loading: boolean;
  onConfirm(): void;
  onCancel(): void;
}

/** 写操作二次确认（AGENTS.md §11.4）：请求期间按钮 disabled 并显示处理中 */
export default function ConfirmDialog({
  open,
  title,
  children,
  confirmLabel,
  loading,
  onConfirm,
  onCancel,
}: ConfirmDialogProps) {
  useEffect(() => {
    if (!open) return;
    const onKeyDown = (event: KeyboardEvent): void => {
      if (event.key === 'Escape' && !loading) onCancel();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [open, loading, onCancel]);

  if (!open) return null;
  return (
    <div className="fixed inset-0 z-40 flex items-center justify-center bg-slate-950/40 p-6 backdrop-blur-[2px]">
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="confirm-dialog-title"
        className="w-full max-w-sm animate-fade-in-up rounded-xl bg-white p-5 shadow-lift"
      >
        <h2 id="confirm-dialog-title" className="text-base font-semibold text-slate-900">
          {title}
        </h2>
        <div className="mt-2 text-sm leading-relaxed text-slate-600">{children}</div>
        <div className="mt-5 flex justify-end gap-2">
          <Button variant="secondary" disabled={loading} onClick={onCancel}>
            取消
          </Button>
          <Button variant="primary" loading={loading} onClick={onConfirm}>
            {loading ? '处理中…' : confirmLabel}
          </Button>
        </div>
      </div>
    </div>
  );
}
