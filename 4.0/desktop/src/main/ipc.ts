import type {
  ConfigSavePayload,
  FetchProviderModelsRequest,
  TestQqRequest,
} from '../shared/config';
import { INVOKE_CHANNELS, IPC_CHANNELS, type InvokeChannel, type IpcResult } from '../shared/ipc';
import {
  ConfigValidationError,
  StorageCorruptError,
  StorageUnavailableError,
} from './configStore';

/** ipcMain 的最小形状（测试中可替换） */
export interface IpcMainLike {
  handle(
    channel: string,
    listener: (event: IpcEventLike, ...args: unknown[]) => Promise<unknown> | unknown,
  ): void;
}

export interface IpcEventLike {
  senderFrame: { url: string } | null;
}

export interface IpcHandlers {
  [IPC_CHANNELS.backendGetStatus]: () => Promise<IpcResult<unknown>>;
  [IPC_CHANNELS.backendRestart]: () => Promise<IpcResult<unknown>>;
  [IPC_CHANNELS.backendOpenLog]: () => Promise<IpcResult<unknown>>;
  [IPC_CHANNELS.authGetStatus]: () => Promise<IpcResult<unknown>>;
  [IPC_CHANNELS.authSetup]: (
    password: string,
    recoveryQuestion: string,
    recoveryAnswer: string,
  ) => Promise<IpcResult<unknown>>;
  [IPC_CHANNELS.authVerify]: (password: string) => Promise<IpcResult<unknown>>;
  [IPC_CHANNELS.authAutoLogin]: () => Promise<IpcResult<unknown>>;
  [IPC_CHANNELS.authRememberDevice]: (token: string) => Promise<IpcResult<unknown>>;
  [IPC_CHANNELS.authForgetDevice]: (token: string) => Promise<IpcResult<unknown>>;
  [IPC_CHANNELS.authRecover]: (
    answer: string,
    newPassword: string,
  ) => Promise<IpcResult<unknown>>;
  [IPC_CHANNELS.authSetRecovery]: (
    token: string,
    recoveryQuestion: string,
    recoveryAnswer: string,
  ) => Promise<IpcResult<unknown>>;
  [IPC_CHANNELS.authChangePassword]: (
    token: string,
    currentPassword: string,
    newPassword: string,
  ) => Promise<IpcResult<unknown>>;
  [IPC_CHANNELS.authLogout]: (token: string) => Promise<IpcResult<unknown>>;
  [IPC_CHANNELS.configRead]: (token: string) => Promise<IpcResult<unknown>>;
  [IPC_CHANNELS.configSave]: (
    token: string,
    payload: ConfigSavePayload,
  ) => Promise<IpcResult<unknown>>;
  [IPC_CHANNELS.configTestQq]: (
    token: string,
    request?: TestQqRequest,
  ) => Promise<IpcResult<unknown>>;
  [IPC_CHANNELS.configFetchProviderModels]: (
    token: string,
    request: FetchProviderModelsRequest,
  ) => Promise<IpcResult<unknown>>;
  [IPC_CHANNELS.configSetAdapterField]: (
    token: string,
    instanceId: string,
    fieldKey: string,
    value: string,
  ) => Promise<IpcResult<unknown>>;
  [IPC_CHANNELS.xianyuOpenLogin]: () => Promise<IpcResult<unknown>>;
}

function isString(value: unknown, maxLen = 4096): value is string {
  return typeof value === 'string' && value.length <= maxLen;
}

function isPlainObject(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

async function dispatch(
  channel: InvokeChannel,
  handlers: IpcHandlers,
  args: unknown[],
): Promise<IpcResult<unknown>> {
  switch (channel) {
    case IPC_CHANNELS.backendGetStatus:
    case IPC_CHANNELS.backendRestart:
    case IPC_CHANNELS.backendOpenLog:
    case IPC_CHANNELS.authGetStatus:
    case IPC_CHANNELS.authAutoLogin:
    case IPC_CHANNELS.xianyuOpenLogin:
      if (args.length !== 0) return { ok: false, code: 'invalid_args' };
      return handlers[channel]();

    case IPC_CHANNELS.authSetup:
      if (
        args.length !== 3 ||
        !isString(args[0], 256) ||
        !isString(args[1], 256) ||
        !isString(args[2], 256)
      ) {
        return { ok: false, code: 'invalid_args' };
      }
      return handlers[channel](args[0], args[1], args[2]);

    case IPC_CHANNELS.authVerify:
      if (args.length !== 1 || !isString(args[0], 256)) return { ok: false, code: 'invalid_args' };
      return handlers[channel](args[0]);

    case IPC_CHANNELS.authRecover:
      if (
        args.length !== 2 ||
        !isString(args[0], 256) ||
        !isString(args[1], 256)
      ) {
        return { ok: false, code: 'invalid_args' };
      }
      return handlers[channel](args[0], args[1]);

    case IPC_CHANNELS.authSetRecovery:
      if (
        args.length !== 3 ||
        !isString(args[0], 256) ||
        !isString(args[1], 256) ||
        !isString(args[2], 256)
      ) {
        return { ok: false, code: 'invalid_args' };
      }
      return handlers[channel](args[0], args[1], args[2]);

    case IPC_CHANNELS.authRememberDevice:
    case IPC_CHANNELS.authForgetDevice:
      if (args.length !== 1 || !isString(args[0], 256)) {
        return { ok: false, code: 'invalid_args' };
      }
      return handlers[channel](args[0]);

    case IPC_CHANNELS.authChangePassword:
      if (
        args.length !== 3 ||
        !isString(args[0], 256) ||
        !isString(args[1], 256) ||
        !isString(args[2], 256)
      ) {
        return { ok: false, code: 'invalid_args' };
      }
      return handlers[channel](args[0], args[1], args[2]);

    case IPC_CHANNELS.authLogout:
    case IPC_CHANNELS.configRead:
      if (args.length !== 1 || !isString(args[0], 256)) return { ok: false, code: 'invalid_args' };
      return handlers[channel](args[0]);

    case IPC_CHANNELS.configSave: {
      if (args.length !== 2 || !isString(args[0], 256) || !isPlainObject(args[1])) {
        return { ok: false, code: 'invalid_args' };
      }
      const raw = args[1];
      if (!isPlainObject(raw.config)) return { ok: false, code: 'invalid_args' };
      if (raw.secrets !== undefined && !isPlainObject(raw.secrets)) {
        return { ok: false, code: 'invalid_args' };
      }
      return handlers[channel](args[0], raw as unknown as ConfigSavePayload);
    }

    case IPC_CHANNELS.configTestQq: {
      if (args.length < 1 || args.length > 2 || !isString(args[0], 256)) {
        return { ok: false, code: 'invalid_args' };
      }
      if (args.length === 2 && args[1] !== undefined && !isPlainObject(args[1])) {
        return { ok: false, code: 'invalid_args' };
      }
      return handlers[channel](args[0], args[1] as TestQqRequest | undefined);
    }

    case IPC_CHANNELS.configFetchProviderModels: {
      if (args.length !== 2 || !isString(args[0], 256) || !isPlainObject(args[1])) {
        return { ok: false, code: 'invalid_args' };
      }
      const raw = args[1];
      if (
        !isString(raw.baseUrl, 2048) ||
        (raw.apiKeyEnv !== undefined && !isString(raw.apiKeyEnv, 256)) ||
        (raw.apiKey !== undefined && !isString(raw.apiKey, 4096))
      ) {
        return { ok: false, code: 'invalid_args' };
      }
      return handlers[channel](args[0], raw as unknown as FetchProviderModelsRequest);
    }

    case IPC_CHANNELS.configSetAdapterField:
      if (
        args.length !== 4 ||
        !isString(args[0], 256) ||
        !isString(args[1], 128) ||
        !isString(args[2], 128) ||
        !isString(args[3], 4096)
      ) {
        return { ok: false, code: 'invalid_args' };
      }
      return handlers[channel](args[0], args[1], args[2], args[3]);
  }
}

/**
 * 注册 IPC 白名单（AGENTS.md §11.3）：
 * - 只注册 INVOKE_CHANNELS 里的通道；
 * - 校验发送方页面来自本应用（防止被导航到外部页面后调用）；
 * - 校验入参类型与数量，非法入参返回可读错误码且不执行副作用；
 * - 处理函数抛错时屏蔽堆栈，只返回可读错误码。
 */
export function registerIpcHandlers(
  ipc: IpcMainLike,
  handlers: IpcHandlers,
  isTrustedSender: (url: string) => boolean,
  onError: (channel: string, error: unknown) => void = () => undefined,
): void {
  for (const channel of INVOKE_CHANNELS) {
    ipc.handle(channel, async (event, ...args): Promise<IpcResult<unknown>> => {
      const url = event.senderFrame?.url ?? '';
      if (!isTrustedSender(url)) return { ok: false, code: 'forbidden_sender' };
      try {
        return await dispatch(channel, handlers, args);
      } catch (error) {
        if (error instanceof StorageUnavailableError || error instanceof StorageCorruptError) {
          return { ok: false, code: 'storage_unavailable' };
        }
        if (error instanceof ConfigValidationError) {
          return { ok: false, code: 'invalid_args' };
        }
        onError(channel, error);
        return { ok: false, code: 'internal' };
      }
    });
  }
}

/** 渲染进程页面来源判断：生产 app://desktop，开发态为 electron-vite 给出的 dev server 地址 */
export function makeTrustedSenderCheck(devServerUrl: string | undefined): (url: string) => boolean {
  const devOrigin = devServerUrl ? safeOrigin(devServerUrl) : null;
  return (url: string) => {
    if (url.startsWith('app://desktop/')) return true;
    return devOrigin !== null && safeOrigin(url) === devOrigin;
  };
}

function safeOrigin(url: string): string | null {
  try {
    return new URL(url).origin;
  } catch {
    return null;
  }
}
