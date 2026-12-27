import type { BackendStatus, DesktopAPI, IpcResult } from '../../shared/ipc';

/** preload 注入的桌面 API；普通浏览器 / 测试环境下为 null */
export function getDesktopAPI(): DesktopAPI | null {
  return typeof window !== 'undefined' && window.desktopAPI ? window.desktopAPI : null;
}

export type BackendIpcResult = IpcResult<BackendStatus>;
