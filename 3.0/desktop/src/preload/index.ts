import { contextBridge, ipcRenderer, type IpcRendererEvent } from 'electron';
import type { XianyuLoginResponse } from '../shared/api';
import type {
  AuthSession,
  AuthStatus,
  ConfigSavePayload,
  ConfigSnapshot,
  TestQqRequest,
  TestQqResult,
} from '../shared/config';
import {
  IPC_CHANNELS,
  type BackendStatus,
  type DesktopAPI,
  type IpcResult,
  type WechatBridgeProcessStatus,
} from '../shared/ipc';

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
  auth: {
    getStatus: () =>
      ipcRenderer.invoke(IPC_CHANNELS.authGetStatus) as Promise<IpcResult<AuthStatus>>,
    setup: (password: string) =>
      ipcRenderer.invoke(IPC_CHANNELS.authSetup, password) as Promise<IpcResult<AuthSession>>,
    verify: (password: string) =>
      ipcRenderer.invoke(IPC_CHANNELS.authVerify, password) as Promise<IpcResult<AuthSession>>,
    changePassword: (token: string, currentPassword: string, newPassword: string) =>
      ipcRenderer.invoke(
        IPC_CHANNELS.authChangePassword,
        token,
        currentPassword,
        newPassword,
      ) as Promise<IpcResult<null>>,
    logout: (token: string) =>
      ipcRenderer.invoke(IPC_CHANNELS.authLogout, token) as Promise<IpcResult<null>>,
  },
  config: {
    read: (token: string) =>
      ipcRenderer.invoke(IPC_CHANNELS.configRead, token) as Promise<IpcResult<ConfigSnapshot>>,
    save: (token: string, payload: ConfigSavePayload) =>
      ipcRenderer.invoke(IPC_CHANNELS.configSave, token, payload) as Promise<
        IpcResult<ConfigSnapshot>
      >,
    testQq: (token: string, request?: TestQqRequest) =>
      ipcRenderer.invoke(IPC_CHANNELS.configTestQq, token, request) as Promise<
        IpcResult<TestQqResult>
      >,
  },
  xianyu: {
    openLogin: () =>
      ipcRenderer.invoke(IPC_CHANNELS.xianyuOpenLogin) as Promise<IpcResult<XianyuLoginResponse>>,
  },
  wechat: {
    openLogin: (token: string) =>
      ipcRenderer.invoke(IPC_CHANNELS.wechatOpenLogin, token) as Promise<IpcResult<null>>,
    bridgeStatus: (token: string) =>
      ipcRenderer.invoke(IPC_CHANNELS.wechatBridgeStatus, token) as Promise<
        IpcResult<WechatBridgeProcessStatus>
      >,
    startBridge: (token: string) =>
      ipcRenderer.invoke(IPC_CHANNELS.wechatBridgeStart, token) as Promise<
        IpcResult<WechatBridgeProcessStatus>
      >,
    stopBridge: (token: string) =>
      ipcRenderer.invoke(IPC_CHANNELS.wechatBridgeStop, token) as Promise<
        IpcResult<WechatBridgeProcessStatus>
      >,
  },
};

contextBridge.exposeInMainWorld('desktopAPI', desktopAPI);
