import type { DesktopAPI } from '../shared/ipc';

declare global {
  interface Window {
    /** 由 preload 通过 contextBridge 注入；在普通浏览器或测试环境下不存在 */
    desktopAPI?: DesktopAPI;
  }
}

export {};
