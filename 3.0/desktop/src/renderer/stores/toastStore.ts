import { create } from 'zustand';

export type ToastKind = 'success' | 'error' | 'info';

export interface Toast {
  id: number;
  kind: ToastKind;
  text: string;
}

interface ToastState {
  toasts: Toast[];
  push(kind: ToastKind, text: string): void;
  dismiss(id: number): void;
}

export const TOAST_DURATION_MS = 4000;
const MAX_TOASTS = 4;
let nextId = 1;

/** 全局 Toast（AGENTS.md §11.7）；只存 UI 文案，不存任何凭证 */
export const useToastStore = create<ToastState>((set, get) => ({
  toasts: [],
  push(kind, text) {
    const current = get().toasts;
    // 轮询等重复错误合并为一条，避免提示刷屏。
    if (current.length > 0) {
      const last = current[current.length - 1];
      if (last.kind === kind && last.text === text) return;
    }
    const id = nextId++;
    set((state) => ({ toasts: [...state.toasts, { id, kind, text }].slice(-MAX_TOASTS) }));
    setTimeout(() => get().dismiss(id), TOAST_DURATION_MS);
  },
  dismiss(id) {
    set((state) => ({ toasts: state.toasts.filter((toast) => toast.id !== id) }));
  },
}));

export const toast = {
  success: (text: string) => useToastStore.getState().push('success', text),
  error: (text: string) => useToastStore.getState().push('error', text),
  info: (text: string) => useToastStore.getState().push('info', text),
};
