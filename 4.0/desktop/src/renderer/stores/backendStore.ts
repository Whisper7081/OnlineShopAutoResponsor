import { create } from 'zustand';
import type { BackendStatus } from '../../shared/ipc';

interface BackendState {
  /** 主进程推送的后端子进程状态；null = 尚未获取（或非 Electron 环境） */
  status: BackendStatus | null;
  setStatus(status: BackendStatus): void;
}

export const useBackendStore = create<BackendState>((set) => ({
  status: null,
  setStatus(status) {
    set({ status });
  },
}));
