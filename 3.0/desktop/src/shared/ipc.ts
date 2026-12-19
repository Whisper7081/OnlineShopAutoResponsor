import type { XianyuLoginResponse } from './api';
import type {
  AuthSession,
  AuthStatus,
  ConfigSavePayload,
  ConfigSnapshot,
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
  authChangePassword: 'auth:change-password',
  authLogout: 'auth:logout',
  // 配置与密钥（全部强制校验 session token）
  configRead: 'config:read',
  configSave: 'config:save',
  configTestQq: 'config:test-qq',
  // 闲鱼内置扫码窗口自动抓取 Cookie（Cookie 不经过渲染进程）
  xianyuOpenLogin: 'xianyu:open-login',
  // 在系统浏览器打开本机个人微信桥接的扫码页（二维码不经过渲染进程）
  wechatOpenLogin: 'wechat:open-login',
  // 桌面端托管的独立个人微信桥接进程
  wechatBridgeStatus: 'wechat:bridge-status',
  wechatBridgeStart: 'wechat:bridge-start',
  wechatBridgeStop: 'wechat:bridge-stop',
} as const;

/** 允许渲染进程 invoke 的通道白名单（主进程注册时逐一校验） */
export const INVOKE_CHANNELS = [
  IPC_CHANNELS.backendGetStatus,
  IPC_CHANNELS.backendRestart,
  IPC_CHANNELS.backendOpenLog,
  IPC_CHANNELS.authGetStatus,
  IPC_CHANNELS.authSetup,
  IPC_CHANNELS.authVerify,
  IPC_CHANNELS.authChangePassword,
  IPC_CHANNELS.authLogout,
  IPC_CHANNELS.configRead,
  IPC_CHANNELS.configSave,
  IPC_CHANNELS.configTestQq,
  IPC_CHANNELS.xianyuOpenLogin,
  IPC_CHANNELS.wechatOpenLogin,
  IPC_CHANNELS.wechatBridgeStatus,
  IPC_CHANNELS.wechatBridgeStart,
  IPC_CHANNELS.wechatBridgeStop,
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

export type WechatBridgePhase = 'stopped' | 'starting' | 'running' | 'failed';

/** 桌面端托管的个人微信桥接进程状态；不包含口令、二维码或联系人标识 */
export interface WechatBridgeProcessStatus {
  phase: WechatBridgePhase;
  /** 是否由当前桌面端进程启动并管理 */
  managed: boolean;
  port: number | null;
  message: string;
  updatedAt: string;
}

/** IPC 调用结果：失败时只返回可读错误码，由渲染进程映射文案（AGENTS.md §11.3） */
export type IpcResult<T> =
  | { ok: true; data: T }
  | { ok: false; code: IpcErrorCode; retryAfterSeconds?: number };

export type IpcErrorCode =
  | 'invalid_args'
  | 'forbidden_sender'
  | 'log_unavailable'
  | 'unauthorized'
  | 'invalid_password'
  | 'password_already_set'
  | 'password_not_set'
  | 'password_too_short'
  | 'locked'
  | 'storage_unavailable'
  | 'login_cancelled'
  | 'backend_unreachable'
  | 'wechat_bridge_unavailable'
  | 'internal';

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
    setup(password: string): Promise<IpcResult<AuthSession>>;
    verify(password: string): Promise<IpcResult<AuthSession>>;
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
  };
  xianyu: {
    openLogin(): Promise<IpcResult<XianyuLoginResponse>>;
  };
  wechat: {
    openLogin(token: string): Promise<IpcResult<null>>;
    bridgeStatus(token: string): Promise<IpcResult<WechatBridgeProcessStatus>>;
    startBridge(token: string): Promise<IpcResult<WechatBridgeProcessStatus>>;
    stopBridge(token: string): Promise<IpcResult<WechatBridgeProcessStatus>>;
  };
}
