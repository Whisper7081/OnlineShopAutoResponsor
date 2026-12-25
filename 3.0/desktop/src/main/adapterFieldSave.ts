import { ADAPTER_FIELD_TARGETS } from '../shared/adapterConfig';
import type { AppConfig, ConfigSavePayload } from '../shared/config';
import type { AdapterFieldSaveResult, IpcResult } from '../shared/ipc';

export interface AdapterFieldSaveDeps {
  /** 仅用于持久化：ConfigStore 或其测试替身 */
  store: { save(payload: ConfigSavePayload): unknown };
  /** 将 Cookie 交给本机后端校验并写入系统钥匙串；不返回 Cookie 内容 */
  submitXianyuCookie(cookie: string): Promise<{ ok: boolean; message?: string }>;
}

export interface AdapterFieldSaveInput {
  authorized: boolean;
  instanceId: string;
  fieldKey: string;
  value: string;
}

/**
 * 通用接入 Schema 字段保存：
 * - 只允许 shared/adapterConfig.ts 白名单里的字段；
 * - select 字段校验可选值，string 字段按配置类型写入；
 * - 密钥字段写入 ConfigStore 的加密 secrets，明文不进入 config.json；
 * - 闲鱼 Cookie 交给后端校验并写入系统钥匙串，不写入桌面端配置。
 */
export async function saveAdapterField(
  deps: AdapterFieldSaveDeps,
  input: AdapterFieldSaveInput,
): Promise<IpcResult<AdapterFieldSaveResult>> {
  if (!input.authorized) return { ok: false, code: 'unauthorized' };
  const spec = ADAPTER_FIELD_TARGETS[input.fieldKey];
  if (!spec || spec.instanceId !== input.instanceId) {
    return { ok: false, code: 'invalid_args' };
  }
  const target = spec.target;

  if (target.kind === 'xianyu-cookie') {
    const cookie = input.value.trim();
    if (!cookie) {
      return { ok: true, data: { ok: false, message: '请输入闲鱼 Cookie', restartRequired: false } };
    }
    try {
      const result = await deps.submitXianyuCookie(cookie);
      return {
        ok: true,
        data: {
          ok: result.ok,
          message:
            result.message ||
            (result.ok ? 'Cookie 校验通过并已保存到系统钥匙串' : 'Cookie 校验未通过'),
          restartRequired: false,
        },
      };
    } catch {
      return {
        ok: true,
        data: { ok: false, message: '无法连接本地服务，请确认后端已启动', restartRequired: false },
      };
    }
  }

  if (target.kind === 'secret') {
    if (!input.value.trim()) {
      return { ok: true, data: { ok: false, message: '内容不能为空', restartRequired: false } };
    }
    deps.store.save({ config: {}, secrets: { [target.secretKey]: input.value } });
    return {
      ok: true,
      data: { ok: true, message: '已保存到系统安全存储，重启后端后生效', restartRequired: true },
    };
  }

  if (target.valueType === 'select' && !target.options?.includes(input.value)) {
    return { ok: false, code: 'invalid_args' };
  }
  const patch: Partial<AppConfig> = {};
  if (target.valueType === 'boolean') {
    if (input.value !== 'true' && input.value !== 'false') {
      return { ok: false, code: 'invalid_args' };
    }
    (patch as Record<string, unknown>)[target.configKey] = input.value === 'true';
  } else {
    (patch as Record<string, unknown>)[target.configKey] = input.value.trim();
  }
  deps.store.save({ config: patch });
  return {
    ok: true,
    data: { ok: true, message: '已保存，重启后端后生效', restartRequired: true },
  };
}
