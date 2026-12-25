import { contextBridge, ipcRenderer, type IpcRendererEvent } from 'electron';
import type { XianyuLoginResponse } from '../shared/api';
import type {
  AuthSession,
  AuthStatus,
  ConfigSavePayload,
  ConfigSnapshot,
  FetchProviderModelsRequest,
  ProviderModelsResult,
  TestQqRequest,
  TestQqResult,
} from '../shared/config';
import {
  IPC_CHANNELS,
  type AdapterFieldSaveResult,
  type BackendStatus,
  type DesktopAPI,
  type IpcResult,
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
    setup: (password: string, recoveryQuestion: string, recoveryAnswer: string) =>
      ipcRenderer.invoke(
        IPC_CHANNELS.authSetup,
        password,
        recoveryQuestion,
        recoveryAnswer,
      ) as Promise<IpcResult<AuthSession>>,
    verify: (password: string) =>
      ipcRenderer.invoke(IPC_CHANNELS.authVerify, password) as Promise<IpcResult<AuthSession>>,
    autoLogin: () =>
      ipcRenderer.invoke(IPC_CHANNELS.authAutoLogin) as Promise<IpcResult<AuthSession>>,
    rememberDevice: (token: string) =>
      ipcRenderer.invoke(IPC_CHANNELS.authRememberDevice, token) as Promise<IpcResult<null>>,
    forgetDevice: (token: string) =>
      ipcRenderer.invoke(IPC_CHANNELS.authForgetDevice, token) as Promise<IpcResult<null>>,
    recover: (answer: string, newPassword: string) =>
      ipcRenderer.invoke(IPC_CHANNELS.authRecover, answer, newPassword) as Promise<
        IpcResult<AuthSession>
      >,
    setRecovery: (token: string, recoveryQuestion: string, recoveryAnswer: string) =>
      ipcRenderer.invoke(
        IPC_CHANNELS.authSetRecovery,
        token,
        recoveryQuestion,
        recoveryAnswer,
      ) as Promise<IpcResult<null>>,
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
    fetchProviderModels: (token: string, request: FetchProviderModelsRequest) =>
      ipcRenderer.invoke(
        IPC_CHANNELS.configFetchProviderModels,
        token,
        request,
      ) as Promise<IpcResult<ProviderModelsResult>>,
    setAdapterField: (token: string, instanceId: string, fieldKey: string, value: string) =>
      ipcRenderer.invoke(
        IPC_CHANNELS.configSetAdapterField,
        token,
        instanceId,
        fieldKey,
        value,
      ) as Promise<IpcResult<AdapterFieldSaveResult>>,
  },
  xianyu: {
    openLogin: () =>
      ipcRenderer.invoke(IPC_CHANNELS.xianyuOpenLogin) as Promise<IpcResult<XianyuLoginResponse>>,
  },
};

contextBridge.exposeInMainWorld('desktopAPI', desktopAPI);
