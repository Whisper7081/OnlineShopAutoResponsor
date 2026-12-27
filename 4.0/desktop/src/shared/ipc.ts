import type { XianyuLoginResponse } from './api';
import type {
  AuthSession,
  AuthStatus,
  ConfigSavePayload,
  ConfigSnapshot,
  FetchProviderModelsRequest,
  ProviderModelsResult,
  TestQqRequest,
  TestQqResult,
} from './config';

/**
 * 主进程 / preload / 渲染进程共享的 IPC 契约（AGENTS.md §11.3）。
 * 通道命名 `domain:action`；preload 只暴露下面列出的方法，禁止通用 send/invoke。
 */

export const IPC_CHANNELS = {
  backendGetStatus: 'backend:get-status',
  backendRestart: 'backend:restart',
  backendOpenLog: 'backend:open-log',
  /** 主进程 → 渲染进程的推送事件 */
  backendStatusChanged: 'backend:status-changed',
  // 密码门与短期 session token（AGENTS.md §11.6）
  authGetStatus: 'auth:get-status',
  authSetup: 'auth:setup',
  authVerify: 'auth:verify',
  authAutoLogin: 'auth:auto-login',
  authRememberDevice: 'auth:remember-device',
  authForgetDevice: 'auth:forget-device',
  authRecover: 'auth:recover',
  authSetRecovery: 'auth:set-recovery',
  authChangePassword: 'auth:change-password',
  authLogout: 'auth:logout',
  // 配置与密钥（全部强制校验 session token）
  configRead: 'config:read',
  configSave: 'config:save',
  configTestQq: 'config:test-qq',
  configFetchProviderModels: 'config:fetch-provider-models',
  configSetAdapterField: 'config:set-adapter-field',
  // 闲鱼内置扫码窗口自动抓取 Cookie（Cookie 不经过渲染进程）
  xianyuOpenLogin: 'xianyu:open-login',
} as const;

/** 允许渲染进程 invoke 的通道白名单（主进程注册时逐一校验） */
export const INVOKE_CHANNELS = [
  IPC_CHANNELS.backendGetStatus,
  IPC_CHANNELS.backendRestart,
  IPC_CHANNELS.backendOpenLog,
  IPC_CHANNELS.authGetStatus,
  IPC_CHANNELS.authSetup,
  IPC_CHANNELS.authVerify,
  IPC_CHANNELS.authAutoLogin,
  IPC_CHANNELS.authRememberDevice,
  IPC_CHANNELS.authForgetDevice,
  IPC_CHANNELS.authRecover,
  IPC_CHANNELS.authSetRecovery,
  IPC_CHANNELS.authChangePassword,
  IPC_CHANNELS.authLogout,
  IPC_CHANNELS.configRead,
  IPC_CHANNELS.configSave,
  IPC_CHANNELS.configTestQq,
  IPC_CHANNELS.configFetchProviderModels,
  IPC_CHANNELS.configSetAdapterField,
  IPC_CHANNELS.xianyuOpenLogin,
] as const;

export type InvokeChannel = (typeof INVOKE_CHANNELS)[number];

/**
 * 后端子进程阶段：
 * - starting：正在启动并探活
 * - ready：/healthz 探活成功
 * - failed：启动失败（探活超时或进程启动即退出）
 * - crashed：运行中退出
 * - stopped：应用退出时主动停止
 */
export type BackendPhase = 'starting' | 'ready' | 'failed' | 'crashed' | 'stopped';

/** managed = 由桌面端拉起；external = 端口上已有后端（如开发者手动启动），桌面端只探活不管理 */
export type BackendMode = 'managed' | 'external';

export interface BackendStatus {
  phase: BackendPhase;
  mode: BackendMode | null;
  port: number;
  /** 面向用户的可读文案，不含堆栈与文件路径 */
  message: string;
  exitCode: number | null;
  updatedAt: string;
}

/** IPC 调用结果：失败时只返回可读错误码，由渲染进程映射文案（AGENTS.md §11.3） */
export type IpcResult<T> =
  | { ok: true; data: T }
  | { ok: false; code: IpcErrorCode; retryAfterSeconds?: number; attemptsRemaining?: number };

export type IpcErrorCode =
  | 'invalid_args'
  | 'forbidden_sender'
  | 'log_unavailable'
  | 'unauthorized'
  | 'invalid_password'
  | 'password_already_set'
  | 'password_not_set'
  | 'password_too_short'
  | 'recovery_not_set'
  | 'recovery_invalid'
  | 'locked'
  | 'storage_unavailable'
  | 'login_cancelled'
  | 'backend_unreachable'
  | 'internal';

/** 通用接入字段保存结果；ok=false 时 message 为可读原因（如 Cookie 校验未通过） */
export interface AdapterFieldSaveResult {
  ok: boolean;
  message: string;
  restartRequired?: boolean;
}

/** preload 通过 contextBridge 暴露到 window.desktopAPI 的形状 */
export interface DesktopAPI {
  backend: {
    getStatus(): Promise<IpcResult<BackendStatus>>;
    restart(): Promise<IpcResult<BackendStatus>>;
    openLog(): Promise<IpcResult<null>>;
    /** 订阅状态变化，返回取消订阅函数 */
    onStatusChange(listener: (status: BackendStatus) => void): () => void;
  };
  auth: {
    getStatus(): Promise<IpcResult<AuthStatus>>;
    setup(
      password: string,
      recoveryQuestion: string,
      recoveryAnswer: string,
    ): Promise<IpcResult<AuthSession>>;
    verify(password: string): Promise<IpcResult<AuthSession>>;
    autoLogin(): Promise<IpcResult<AuthSession>>;
    rememberDevice(token: string): Promise<IpcResult<null>>;
    forgetDevice(token: string): Promise<IpcResult<null>>;
    recover(answer: string, newPassword: string): Promise<IpcResult<AuthSession>>;
    setRecovery(
      token: string,
      recoveryQuestion: string,
      recoveryAnswer: string,
    ): Promise<IpcResult<null>>;
    changePassword(
      token: string,
      currentPassword: string,
      newPassword: string,
    ): Promise<IpcResult<null>>;
    logout(token: string): Promise<IpcResult<null>>;
  };
  config: {
    read(token: string): Promise<IpcResult<ConfigSnapshot>>;
    save(token: string, payload: ConfigSavePayload): Promise<IpcResult<ConfigSnapshot>>;
    testQq(token: string, request?: TestQqRequest): Promise<IpcResult<TestQqResult>>;
    /** 使用草稿 Key 或主进程 safeStorage 中已保存的 Key 请求供应商 /models，只返回模型名 */
    fetchProviderModels(
      token: string,
      request: FetchProviderModelsRequest,
    ): Promise<IpcResult<ProviderModelsResult>>;
    setAdapterField(
      token: string,
      instanceId: string,
      fieldKey: string,
      value: string,
    ): Promise<IpcResult<AdapterFieldSaveResult>>;
  };
  xianyu: {
    openLogin(): Promise<IpcResult<XianyuLoginResponse>>;
  };
}
