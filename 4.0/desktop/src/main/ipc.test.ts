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
    [IPC_CHANNELS.authAutoLogin]: vi.fn(async () => ({ ok: true as const, data: {} })),
    [IPC_CHANNELS.authRememberDevice]: vi.fn(async () => ({ ok: true as const, data: null })),
    [IPC_CHANNELS.authForgetDevice]: vi.fn(async () => ({ ok: true as const, data: null })),
    [IPC_CHANNELS.authRecover]: vi.fn(async () => ({ ok: true as const, data: {} })),
    [IPC_CHANNELS.authSetRecovery]: vi.fn(async () => ({ ok: true as const, data: null })),
    [IPC_CHANNELS.authChangePassword]: vi.fn(async () => ({ ok: true as const, data: null })),
    [IPC_CHANNELS.authLogout]: vi.fn(async () => ({ ok: true as const, data: null })),
    [IPC_CHANNELS.configRead]: vi.fn(async () => ({ ok: true as const, data: {} })),
    [IPC_CHANNELS.configSave]: vi.fn(async () => ({ ok: true as const, data: {} })),
    [IPC_CHANNELS.configTestQq]: vi.fn(async () => ({ ok: true as const, data: {} })),
    [IPC_CHANNELS.configFetchProviderModels]: vi.fn(async () => ({
      ok: true as const,
      data: {},
    })),
    [IPC_CHANNELS.configSetAdapterField]: vi.fn(async () => ({ ok: true as const, data: {} })),
    [IPC_CHANNELS.xianyuOpenLogin]: vi.fn(async () => ({ ok: true as const, data: {} })),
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

  it('校验身份验证与通用接入字段保存的入参，合法入参分发到对应处理函数', async () => {
    const { ipc, registered } = createFakeIpc();
    const handlers = makeHandlers();
    registerIpcHandlers(ipc, handlers, makeTrustedSenderCheck(undefined));
    const event = { senderFrame: { url: 'app://desktop/index.html' } };

    // 首次设置必须同时提供密码、找回问题、找回答案
    const setupListener = registered.get(IPC_CHANNELS.authSetup)!;
    expect(await setupListener(event, 'secret123')).toEqual({ ok: false, code: 'invalid_args' });
    expect(handlers[IPC_CHANNELS.authSetup]).not.toHaveBeenCalled();
    expect(
      await setupListener(event, 'secret123', '我的宠物叫什么？', 'Milo'),
    ).toEqual({ ok: true, data: {} });
    expect(handlers[IPC_CHANNELS.authSetup]).toHaveBeenCalledWith(
      'secret123',
      '我的宠物叫什么？',
      'Milo',
    );

    // 自动登录不接受任何入参；找回密码恰好两个入参
    const autoLoginListener = registered.get(IPC_CHANNELS.authAutoLogin)!;
    expect(await autoLoginListener(event, 'unexpected')).toEqual({
      ok: false,
      code: 'invalid_args',
    });
    expect(await autoLoginListener(event)).toEqual({ ok: true, data: {} });
    const recoverListener = registered.get(IPC_CHANNELS.authRecover)!;
    expect(await recoverListener(event, 'Milo')).toEqual({ ok: false, code: 'invalid_args' });
    expect(await recoverListener(event, 'Milo', 'newpass2')).toEqual({ ok: true, data: {} });
    expect(handlers[IPC_CHANNELS.authRecover]).toHaveBeenCalledWith('Milo', 'newpass2');

    // 通用接入字段保存必须为 4 个字符串参数，超长值拒绝
    const fieldListener = registered.get(IPC_CHANNELS.configSetAdapterField)!;
    expect(
      await fieldListener(event, 'tok', 'xianyu_default', 'XIANYU_BACKEND'),
    ).toEqual({ ok: false, code: 'invalid_args' });
    expect(
      await fieldListener(event, 'tok', 'xianyu_default', 'XIANYU_BACKEND', 'x'.repeat(4097)),
    ).toEqual({ ok: false, code: 'invalid_args' });
    expect(handlers[IPC_CHANNELS.configSetAdapterField]).not.toHaveBeenCalled();
    expect(
      await fieldListener(event, 'tok', 'xianyu_default', 'XIANYU_BACKEND', 'pyxianyu'),
    ).toEqual({ ok: true, data: {} });
    expect(handlers[IPC_CHANNELS.configSetAdapterField]).toHaveBeenCalledWith(
      'tok',
      'xianyu_default',
      'XIANYU_BACKEND',
      'pyxianyu',
    );
  });

  it('校验获取供应商模型列表的入参并拒绝超长或类型错误的字段', async () => {
    const { ipc, registered } = createFakeIpc();
    const handlers = makeHandlers();
    registerIpcHandlers(ipc, handlers, makeTrustedSenderCheck(undefined));
    const event = { senderFrame: { url: 'app://desktop/index.html' } };
    const listener = registered.get(IPC_CHANNELS.configFetchProviderModels)!;

    expect(await listener(event, 'tok')).toEqual({ ok: false, code: 'invalid_args' });
    expect(await listener(event, 'tok', { baseUrl: 123 })).toEqual({
      ok: false,
      code: 'invalid_args',
    });
    expect(
      await listener(event, 'tok', { baseUrl: 'https://api.example.com/v1', apiKey: 123 }),
    ).toEqual({ ok: false, code: 'invalid_args' });
    expect(
      await listener(event, 'tok', { baseUrl: 'x'.repeat(2049) }),
    ).toEqual({ ok: false, code: 'invalid_args' });
    expect(handlers[IPC_CHANNELS.configFetchProviderModels]).not.toHaveBeenCalled();

    expect(
      await listener(event, 'tok', {
        baseUrl: 'https://api.example.com/v1',
        apiKeyEnv: 'DS_KEY',
        apiKey: 'sk-draft',
      }),
    ).toEqual({ ok: true, data: {} });
    expect(handlers[IPC_CHANNELS.configFetchProviderModels]).toHaveBeenCalledWith('tok', {
      baseUrl: 'https://api.example.com/v1',
      apiKeyEnv: 'DS_KEY',
      apiKey: 'sk-draft',
    });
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
