import { contextBridge, ipcRenderer, type IpcRendererEvent } from 'electron';
import { IPC_CHANNELS, type BackendStatus, type DesktopAPI, type IpcResult } from '../shared/ipc';

/**
 * 白名单 API（AGENTS.md §11.3）：每个方法独立、类型明确；不暴露 ipcRenderer 本身。
 */
const desktopAPI: DesktopAPI = {
  backend: {
    getStatus: () =>
      ipcRenderer.invoke(IPC_CHANNELS.backendGetStatus) as Promise<IpcResult<BackendStatus>>,
    restart: () =>
      ipcRenderer.invoke(IPC_CHANNELS.backendRestart) as Promise<IpcResult<BackendStatus>>,
    openLog: () => ipcRenderer.invoke(IPC_CHANNELS.backendOpenLog) as Promise<IpcResult<null>>,
    onStatusChange(listener) {
      const wrapped = (_event: IpcRendererEvent, status: BackendStatus): void => listener(status);
      ipcRenderer.on(IPC_CHANNELS.backendStatusChanged, wrapped);
      return () => {
        ipcRenderer.removeListener(IPC_CHANNELS.backendStatusChanged, wrapped);
      };
    },
  },
};

contextBridge.exposeInMainWorld('desktopAPI', desktopAPI);
