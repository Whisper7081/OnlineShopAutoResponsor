import { INVOKE_CHANNELS, type InvokeChannel, type IpcResult } from '../shared/ipc';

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

/** 每个通道的处理函数；当前白名单内的通道都不接受参数 */
export type IpcHandlers = { [K in InvokeChannel]: () => Promise<IpcResult<unknown>> };

/**
 * 注册 IPC 白名单（AGENTS.md §11.3）：
 * - 只注册 INVOKE_CHANNELS 里的通道；
 * - 校验发送方页面来自本应用（防止被导航到外部页面后调用）；
 * - 校验入参（当前通道均为无参），非法入参返回可读错误码且不执行副作用；
 * - 处理函数抛错时只返回 `internal`，不把堆栈带到渲染进程。
 */
export function registerIpcHandlers(
  ipc: IpcMainLike,
  handlers: IpcHandlers,
  isTrustedSender: (url: string) => boolean,
  onError: (channel: string, error: unknown) => void = () => undefined,
): void {
  for (const channel of INVOKE_CHANNELS) {
    const handler = handlers[channel];
    ipc.handle(channel, async (event, ...args): Promise<IpcResult<unknown>> => {
      const url = event.senderFrame?.url ?? '';
      if (!isTrustedSender(url)) return { ok: false, code: 'forbidden_sender' };
      if (args.length !== 0) return { ok: false, code: 'invalid_args' };
      try {
        return await handler();
      } catch (error) {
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
