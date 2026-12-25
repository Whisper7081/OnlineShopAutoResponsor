import type { AppConfig, ConfigSnapshot } from './config';

/**
 * 通用接入 Schema 字段 → 桌面端配置的显式白名单映射。
 * 只允许写入下面明确登记的字段；密钥仍经 ConfigStore 的 safeStorage 加密保存。
 */
export type AdapterSecretSaveKey =
  | 'qqBotSecret'
  | 'wecomBotSecret'
  | 'wecomWebhookUrl'
  | 'wechatNotifyTargets'
  | 'wechatAdminUserIds';

export type AdapterFieldTarget =
  | {
      kind: 'config';
      configKey: keyof AppConfig;
      valueType: 'string' | 'boolean' | 'select';
      options?: readonly string[];
    }
  | { kind: 'secret'; secretKey: AdapterSecretSaveKey }
  | { kind: 'xianyu-cookie' };

export interface AdapterFieldTargetSpec {
  instanceId: string;
  target: AdapterFieldTarget;
}

export const ADAPTER_FIELD_TARGETS: Readonly<Record<string, AdapterFieldTargetSpec>> = {
  XIANYU_BACKEND: {
    instanceId: 'xianyu_default',
    target: {
      kind: 'config',
      configKey: 'xianyuBackend',
      valueType: 'select',
      options: ['mock', 'pyxianyu'],
    },
  },
  XIANYU_COOKIE: { instanceId: 'xianyu_default', target: { kind: 'xianyu-cookie' } },
  QQ_BOT_APPID: {
    instanceId: 'qq_default',
    target: { kind: 'config', configKey: 'qqBotAppId', valueType: 'string' },
  },
  QQ_BOT_SECRET: {
    instanceId: 'qq_default',
    target: { kind: 'secret', secretKey: 'qqBotSecret' },
  },
  QQ_TARGET_GROUP_OPENID: {
    instanceId: 'qq_default',
    target: { kind: 'config', configKey: 'qqTargetGroupOpenid', valueType: 'string' },
  },
  QQ_WS_ENABLED: {
    instanceId: 'qq_default',
    target: { kind: 'config', configKey: 'qqWsEnabled', valueType: 'boolean' },
  },
  WECOM_BOT_ID: {
    instanceId: 'wecom_default',
    target: { kind: 'config', configKey: 'wecomBotId', valueType: 'string' },
  },
  WECOM_BOT_SECRET: {
    instanceId: 'wecom_default',
    target: { kind: 'secret', secretKey: 'wecomBotSecret' },
  },
  WECOM_WEBHOOK_URL: {
    instanceId: 'wecom_default',
    target: { kind: 'secret', secretKey: 'wecomWebhookUrl' },
  },
  WECHAT_NOTIFY_TARGETS: {
    instanceId: 'wechat_default',
    target: { kind: 'secret', secretKey: 'wechatNotifyTargets' },
  },
  WECHAT_ADMIN_USER_IDS: {
    instanceId: 'wechat_default',
    target: { kind: 'secret', secretKey: 'wechatAdminUserIds' },
  },
  WECHAT_ALLOW_ALL_MEMBERS: {
    instanceId: 'wechat_default',
    target: { kind: 'config', configKey: 'wechatAllowAllMembers', valueType: 'boolean' },
  },
};

export interface AdapterFieldSnapshotValue {
  /** 非密钥字段的当前值（字符串形式）；密钥与 Cookie 永不返回 */
  value: string;
  /** 是否已配置（密钥看 safeStorage 状态，普通字段看是否非空） */
  configured: boolean;
}

/** 从桌面端配置快照中读取适配器字段的可展示值，不包含任何密钥明文。 */
export function readAdapterFieldValues(
  snapshot: ConfigSnapshot,
): Record<string, AdapterFieldSnapshotValue> {
  const result: Record<string, AdapterFieldSnapshotValue> = {};
  const secrets = snapshot.secrets;
  for (const [fieldKey, spec] of Object.entries(ADAPTER_FIELD_TARGETS)) {
    const target = spec.target;
    if (target.kind === 'config') {
      const value = snapshot.config[target.configKey];
      const text = typeof value === 'boolean' ? String(value) : String(value ?? '');
      result[fieldKey] = { value: text, configured: text.trim() !== '' };
    } else if (target.kind === 'secret') {
      const configured =
        target.secretKey === 'qqBotSecret'
          ? secrets.qqBotSecretConfigured
          : target.secretKey === 'wecomBotSecret'
            ? secrets.wecomBotSecretConfigured
            : target.secretKey === 'wecomWebhookUrl'
              ? secrets.wecomWebhookUrlConfigured
              : target.secretKey === 'wechatNotifyTargets'
                ? secrets.wechatNotifyTargetsConfigured
                : secrets.wechatAdminUserIdsConfigured;
      result[fieldKey] = { value: '', configured };
    } else {
      result[fieldKey] = { value: '', configured: false };
    }
  }
  return result;
}
