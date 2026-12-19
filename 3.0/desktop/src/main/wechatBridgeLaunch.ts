import { existsSync } from 'node:fs';
import path from 'node:path';
import type { BackendLaunchSpec } from './runtimePaths';
import { parseLoopbackWechatBridgeUrl } from './wechatLogin';

export interface WechatBridgeLaunch {
  spec: BackendLaunchSpec;
  port: number;
  env: Record<string, string>;
}

export function resolveWechatBridgeDir(options: {
  isPackaged: boolean;
  resourcesPath: string;
  appPath: string;
  override?: string;
}): string {
  const override = options.override?.trim();
  if (override) return path.resolve(override);
  if (options.isPackaged) return path.join(options.resourcesPath, 'bridge');
  return path.resolve(options.appPath, '..', 'wechat-bridge');
}

/**
 * 解析可由桌面端启动的本机桥接。仅接受配置了显式端口的 loopback HTTP 地址；
 * 口令只进入子进程环境变量，不进入命令行、日志或状态文案。
 */
export function resolveWechatBridgeLaunch(options: {
  bridgeDir: string;
  userDataDir: string;
  execPath: string;
  bridgeUrl: string;
  token: string;
  backendPort: number;
  baseEnv?: NodeJS.ProcessEnv;
}): WechatBridgeLaunch | null {
  const token = options.token.trim();
  const bridgeScript = path.join(options.bridgeDir, 'bridge.mjs');
  if (!token || !existsSync(bridgeScript)) return null;

  const parsed = parseLoopbackWechatBridgeUrl(options.bridgeUrl);
  if (
    !parsed ||
    parsed.protocol !== 'http:' ||
    parsed.hostname !== '127.0.0.1' ||
    !parsed.port ||
    (parsed.pathname !== '' && parsed.pathname !== '/')
  ) {
    return null;
  }
  const port = Number(parsed.port);
  if (
    !Number.isInteger(port) ||
    port < 1 ||
    port > 65535 ||
    !Number.isInteger(options.backendPort) ||
    options.backendPort < 1 ||
    options.backendPort > 65535
  ) {
    return null;
  }

  return {
    spec: {
      command: options.execPath,
      args: [bridgeScript],
      cwd: path.join(options.userDataDir, 'wechat-bridge'),
    },
    port,
    env: {
      ...(options.baseEnv ?? process.env),
      ELECTRON_RUN_AS_NODE: '1',
      WECHAT_BRIDGE_PORT: String(port),
      WECHAT_BRIDGE_TOKEN: token,
      WECHAT_BACKEND_URL: `http://127.0.0.1:${options.backendPort}`,
      WECHATY_NAME: 'xianyu-personal-wechat',
    },
  };
}
