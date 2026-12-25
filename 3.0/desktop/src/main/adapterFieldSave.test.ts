import { mkdtempSync, readFileSync, rmSync } from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { ConfigSavePayload } from '../shared/config';
import { saveAdapterField, type AdapterFieldSaveDeps } from './adapterFieldSave';
import { ConfigStore, type SecretCipher } from './configStore';

function createDeps() {
  const save = vi.fn<(payload: ConfigSavePayload) => unknown>();
  const submitXianyuCookie = vi.fn(async (_cookie: string) => ({ ok: true, message: '已存入' }));
  const deps: AdapterFieldSaveDeps = {
    store: { save },
    submitXianyuCookie,
  };
  return { deps, save, submitXianyuCookie };
}

describe('saveAdapterField', () => {
  const tempDirs: string[] = [];

  afterEach(() => {
    for (const dir of tempDirs.splice(0)) rmSync(dir, { recursive: true, force: true });
  });

  it('未授权、字段未登记或实例不匹配时拒绝且不写入', async () => {
    const { deps, save } = createDeps();
    expect(
      await saveAdapterField(deps, {
        authorized: false,
        instanceId: 'xianyu_default',
        fieldKey: 'XIANYU_BACKEND',
        value: 'pyxianyu',
      }),
    ).toEqual({ ok: false, code: 'unauthorized' });
    expect(
      await saveAdapterField(deps, {
        authorized: true,
        instanceId: 'xianyu_default',
        fieldKey: 'UNKNOWN_FIELD',
        value: 'x',
      }),
    ).toEqual({ ok: false, code: 'invalid_args' });
    expect(
      await saveAdapterField(deps, {
        authorized: true,
        instanceId: 'qq_default',
        fieldKey: 'XIANYU_BACKEND',
        value: 'pyxianyu',
      }),
    ).toEqual({ ok: false, code: 'invalid_args' });
    expect(save).not.toHaveBeenCalled();
  });

  it('select 只接受 schema 声明的选项并写入对应配置字段', async () => {
    const { deps, save } = createDeps();
    expect(
      await saveAdapterField(deps, {
        authorized: true,
        instanceId: 'xianyu_default',
        fieldKey: 'XIANYU_BACKEND',
        value: 'not-a-mode',
      }),
    ).toEqual({ ok: false, code: 'invalid_args' });
    expect(save).not.toHaveBeenCalled();

    const result = await saveAdapterField(deps, {
      authorized: true,
      instanceId: 'xianyu_default',
      fieldKey: 'XIANYU_BACKEND',
      value: 'pyxianyu',
    });
    expect(save).toHaveBeenCalledWith({ config: { xianyuBackend: 'pyxianyu' } });
    expect(result).toEqual({
      ok: true,
      data: { ok: true, message: '已保存，重启后端后生效', restartRequired: true },
    });
  });

  it('string 字段保存到普通配置；密钥字段只写入加密 secrets', async () => {
    const { deps, save } = createDeps();
    const stringResult = await saveAdapterField(deps, {
      authorized: true,
      instanceId: 'qq_default',
      fieldKey: 'QQ_TARGET_GROUP_OPENID',
      value: '  group-openid-1  ',
    });
    expect(save).toHaveBeenLastCalledWith({ config: { qqTargetGroupOpenid: 'group-openid-1' } });
    expect(stringResult.ok).toBe(true);

    const secretResult = await saveAdapterField(deps, {
      authorized: true,
      instanceId: 'qq_default',
      fieldKey: 'QQ_BOT_SECRET',
      value: 'secret-value',
    });
    expect(save).toHaveBeenLastCalledWith({ config: {}, secrets: { qqBotSecret: 'secret-value' } });
    expect(secretResult.ok).toBe(true);
    expect(JSON.stringify(secretResult)).not.toContain('secret-value');

    save.mockClear();
    const emptySecret = await saveAdapterField(deps, {
      authorized: true,
      instanceId: 'qq_default',
      fieldKey: 'QQ_BOT_SECRET',
      value: '   ',
    });
    expect(emptySecret).toEqual({
      ok: true,
      data: { ok: false, message: '内容不能为空', restartRequired: false },
    });
    expect(save).not.toHaveBeenCalled();
  });

  it('闲鱼 Cookie 交给后端校验并写入钥匙串，结果与错误信息都不回显 Cookie', async () => {
    const { deps, submitXianyuCookie, save } = createDeps();
    const result = await saveAdapterField(deps, {
      authorized: true,
      instanceId: 'xianyu_default',
      fieldKey: 'XIANYU_COOKIE',
      value: '  cookie-value-123  ',
    });
    expect(submitXianyuCookie).toHaveBeenCalledWith('cookie-value-123');
    expect(save).not.toHaveBeenCalled();
    expect(result).toEqual({
      ok: true,
      data: { ok: true, message: '已存入', restartRequired: false },
    });
    expect(JSON.stringify(result)).not.toContain('cookie-value-123');

    const failed = await saveAdapterField(deps, {
      authorized: true,
      instanceId: 'xianyu_default',
      fieldKey: 'XIANYU_COOKIE',
      value: 'bad-cookie',
    });
    expect(failed.ok).toBe(true);

    submitXianyuCookie.mockRejectedValueOnce(new Error('cookie-value-leak'));
    const thrown = await saveAdapterField(deps, {
      authorized: true,
      instanceId: 'xianyu_default',
      fieldKey: 'XIANYU_COOKIE',
      value: 'cookie-value-leak',
    });
    expect(thrown).toEqual({
      ok: true,
      data: { ok: false, message: '无法连接本地服务，请确认后端已启动', restartRequired: false },
    });
    expect(JSON.stringify(thrown)).not.toContain('cookie-value-leak');

    submitXianyuCookie.mockClear();
    const empty = await saveAdapterField(deps, {
      authorized: true,
      instanceId: 'xianyu_default',
      fieldKey: 'XIANYU_COOKIE',
      value: '   ',
    });
    expect(empty).toEqual({
      ok: true,
      data: { ok: false, message: '请输入闲鱼 Cookie', restartRequired: false },
    });
    expect(submitXianyuCookie).not.toHaveBeenCalled();
  });

  it('与真实 ConfigStore 衔接：普通字段进 config.json，密钥加密进 secrets.bin', async () => {
    const dir = mkdtempSync(path.join(os.tmpdir(), 'xianyu-adapter-field-'));
    tempDirs.push(dir);
    const cipher: SecretCipher = {
      isEncryptionAvailable: () => true,
      encryptString: (plain) => Buffer.from(`enc:${plain}`, 'utf8'),
      decryptString: (buf) => {
        const text = buf.toString('utf8');
        if (!text.startsWith('enc:')) throw new Error('bad cipher');
        return text.slice(4);
      },
    };
    const store = new ConfigStore(dir, cipher);
    const deps: AdapterFieldSaveDeps = {
      store,
      submitXianyuCookie: vi.fn(async () => ({ ok: true })),
    };

    await saveAdapterField(deps, {
      authorized: true,
      instanceId: 'xianyu_default',
      fieldKey: 'XIANYU_BACKEND',
      value: 'pyxianyu',
    });
    await saveAdapterField(deps, {
      authorized: true,
      instanceId: 'qq_default',
      fieldKey: 'QQ_BOT_SECRET',
      value: 'qq-secret-value',
    });

    const snapshot = store.readSnapshot();
    expect(snapshot.config.xianyuBackend).toBe('pyxianyu');
    expect(snapshot.secrets.qqBotSecretConfigured).toBe(true);
    expect(JSON.stringify(snapshot)).not.toContain('qq-secret-value');
    const rawConfig = readFileSync(path.join(dir, 'config.json'), 'utf8');
    expect(rawConfig).toContain('pyxianyu');
    expect(rawConfig).not.toContain('qq-secret-value');
    expect(store.toBackendEnv().QQ_BOT_SECRET).toBe('qq-secret-value');
  });
});
