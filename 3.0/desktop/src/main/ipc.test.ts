import { describe, expect, it, vi } from 'vitest';
import { INVOKE_CHANNELS, IPC_CHANNELS, type IpcResult } from '../shared/ipc';
import {
  makeTrustedSenderCheck,
  registerIpcHandlers,
  type IpcEventLike,
  type IpcHandlers,
  type IpcMainLike,
} from './ipc';

type Listener = (event: IpcEventLike, ...args: unknown[]) => Promise<unknown> | unknown;

function createFakeIpc() {
  const registered = new Map<string, Listener>();
  const ipc: IpcMainLike = {
    handle(channel, listener) {
      registered.set(channel, listener);
    },
  };
  return { ipc, registered };
}

function makeHandlers(overrides: Partial<IpcHandlers> = {}): IpcHandlers {
  return {
    [IPC_CHANNELS.backendGetStatus]: vi.fn(async () => ({ ok: true as const, data: 'ok' })),
    [IPC_CHANNELS.backendRestart]: vi.fn(async () => ({ ok: true as const, data: 'restarted' })),
    [IPC_CHANNELS.backendOpenLog]: vi.fn(async () => ({ ok: true as const, data: null })),
    [IPC_CHANNELS.authGetStatus]: vi.fn(async () => ({ ok: true as const, data: {} })),
    [IPC_CHANNELS.authSetup]: vi.fn(async () => ({ ok: true as const, data: {} })),
    [IPC_CHANNELS.authVerify]: vi.fn(async () => ({ ok: true as const, data: {} })),
    [IPC_CHANNELS.authChangePassword]: vi.fn(async () => ({ ok: true as const, data: null })),
    [IPC_CHANNELS.authLogout]: vi.fn(async () => ({ ok: true as const, data: null })),
    [IPC_CHANNELS.configRead]: vi.fn(async () => ({ ok: true as const, data: {} })),
    [IPC_CHANNELS.configSave]: vi.fn(async () => ({ ok: true as const, data: {} })),
    [IPC_CHANNELS.configTestQq]: vi.fn(async () => ({ ok: true as const, data: {} })),
    [IPC_CHANNELS.xianyuOpenLogin]: vi.fn(async () => ({ ok: true as const, data: {} })),
    [IPC_CHANNELS.wechatOpenLogin]: vi.fn(async () => ({ ok: true as const, data: null })),
    [IPC_CHANNELS.wechatBridgeStatus]: vi.fn(async () => ({ ok: true as const, data: {} })),
    [IPC_CHANNELS.wechatBridgeStart]: vi.fn(async () => ({ ok: true as const, data: {} })),
    [IPC_CHANNELS.wechatBridgeStop]: vi.fn(async () => ({ ok: true as const, data: {} })),
    ...overrides,
  };
}

describe('registerIpcHandlers', () => {
  it('只注册白名单中的通道', () => {
    const { ipc, registered } = createFakeIpc();
    registerIpcHandlers(ipc, makeHandlers(), () => true);
    expect([...registered.keys()]).toEqual([...INVOKE_CHANNELS]);
  });

  it('拒绝不可信 sender 且不执行处理函数', async () => {
    const { ipc, registered } = createFakeIpc();
    const handlers = makeHandlers();
    registerIpcHandlers(ipc, handlers, makeTrustedSenderCheck(undefined));

    const listener = registered.get(IPC_CHANNELS.backendRestart)!;
    const result = (await listener({ senderFrame: { url: 'https://evil.example/' } })) as IpcResult<unknown>;
    expect(result).toEqual({ ok: false, code: 'forbidden_sender' });
    expect(handlers[IPC_CHANNELS.backendRestart]).not.toHaveBeenCalled();
  });

  it('拒绝多余入参且不执行处理函数', async () => {
    const { ipc, registered } = createFakeIpc();
    const handlers = makeHandlers();
    registerIpcHandlers(ipc, handlers, makeTrustedSenderCheck(undefined));

    const listener = registered.get(IPC_CHANNELS.backendGetStatus)!;
    const result = (await listener(
      { senderFrame: { url: 'app://desktop/index.html' } },
      'unexpected',
    )) as IpcResult<unknown>;
    expect(result).toEqual({ ok: false, code: 'invalid_args' });
    expect(handlers[IPC_CHANNELS.backendGetStatus]).not.toHaveBeenCalled();
  });

  it('处理函数抛错时屏蔽堆栈只返回 internal', async () => {
    const { ipc, registered } = createFakeIpc();
    const onError = vi.fn();
    const handlers = makeHandlers({
      [IPC_CHANNELS.backendOpenLog]: vi.fn(async () => {
        throw new Error('C:\\secret\\trace');
      }),
    });
    registerIpcHandlers(ipc, handlers, () => true, onError);

    const listener = registered.get(IPC_CHANNELS.backendOpenLog)!;
    const result = (await listener({ senderFrame: { url: 'app://desktop/index.html' } })) as IpcResult<unknown>;
    expect(result).toEqual({ ok: false, code: 'internal' });
    expect(onError).toHaveBeenCalledTimes(1);
  });
});

describe('makeTrustedSenderCheck', () => {
  it('允许 app://desktop/ 与开发态 dev server 同源，拒绝其它来源', () => {
    const check = makeTrustedSenderCheck('http://localhost:5173/');
    expect(check('app://desktop/index.html')).toBe(true);
    expect(check('http://localhost:5173/#/sessions')).toBe(true);
    expect(check('http://localhost:5174/')).toBe(false);
    expect(check('file:///C:/index.html')).toBe(false);
    expect(check('not-a-url')).toBe(false);
  });
});
