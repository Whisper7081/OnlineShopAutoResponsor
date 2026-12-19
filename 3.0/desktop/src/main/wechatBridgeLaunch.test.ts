import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { resolveWechatBridgeDir, resolveWechatBridgeLaunch } from './wechatBridgeLaunch';

describe('resolveWechatBridgeDir', () => {
  it('开发态取同级 wechat-bridge，打包态取 resources/bridge，可环境覆盖', () => {
    expect(
      resolveWechatBridgeDir({
        isPackaged: false,
        resourcesPath: 'C:/app/resources',
        appPath: 'C:/repo/3.0/desktop',
      }),
    ).toBe(path.resolve('C:/repo/3.0/desktop', '..', 'wechat-bridge'));
    expect(
      resolveWechatBridgeDir({
        isPackaged: true,
        resourcesPath: 'C:/app/resources',
        appPath: 'C:/app/resources/app.asar',
      }),
    ).toBe(path.join('C:/app/resources', 'bridge'));
    expect(
      resolveWechatBridgeDir({
        isPackaged: true,
        resourcesPath: 'C:/app/resources',
        appPath: 'C:/app/resources/app.asar',
        override: 'C:/custom/bridge',
      }),
    ).toBe(path.resolve('C:/custom/bridge'));
  });
});

describe('resolveWechatBridgeLaunch', () => {
  let tempDir: string;
  let bridgeDir: string;
  let userDataDir: string;

  beforeEach(() => {
    tempDir = mkdtempSync(path.join(os.tmpdir(), 'xianyu-wx-launch-'));
    bridgeDir = path.join(tempDir, 'wechat-bridge');
    userDataDir = path.join(tempDir, 'userData');
  });

  afterEach(() => {
    rmSync(tempDir, { recursive: true, force: true });
  });

  function ensureBridgeScript(): void {
    mkdirSync(bridgeDir, { recursive: true });
    writeFileSync(path.join(bridgeDir, 'bridge.mjs'), '// bridge');
  }

  function options(overrides: Record<string, unknown> = {}) {
    return {
      bridgeDir,
      userDataDir,
      execPath: 'C:/electron/electron.exe',
      bridgeUrl: 'http://127.0.0.1:8787',
      token: 'bridge-test-token',
      backendPort: 10086,
      baseEnv: { PATH: 'C:/bin' },
      ...overrides,
    };
  }

  it('生成仅通过环境变量传递口令的本机桥接启动参数', () => {
    ensureBridgeScript();
    const launch = resolveWechatBridgeLaunch(options());

    expect(launch).not.toBeNull();
    expect(launch && launch.port).toBe(8787);
    expect(launch && launch.spec.command).toBe('C:/electron/electron.exe');
    expect(launch && launch.spec.args).toEqual([path.join(bridgeDir, 'bridge.mjs')]);
    expect(launch && launch.spec.cwd).toBe(path.join(userDataDir, 'wechat-bridge'));
    expect(launch && launch.env.WECHAT_BRIDGE_PORT).toBe('8787');
    expect(launch && launch.env.WECHAT_BRIDGE_TOKEN).toBe('bridge-test-token');
    expect(launch && launch.env.WECHAT_BACKEND_URL).toBe('http://127.0.0.1:10086');
    expect(launch && launch.env.ELECTRON_RUN_AS_NODE).toBe('1');
    expect(launch && JSON.stringify(launch.spec)).not.toContain('bridge-test-token');
  });

  it('缺少口令或桥接脚本、非本机地址、HTTPS 或无显式端口时拒绝托管启动', () => {
    ensureBridgeScript();
    expect(resolveWechatBridgeLaunch(options({ token: '' }))).toBeNull();
    expect(resolveWechatBridgeLaunch(options({ bridgeDir: path.join(tempDir, 'missing') }))).toBeNull();
    expect(resolveWechatBridgeLaunch(options({ bridgeUrl: 'http://192.168.1.2:8787' }))).toBeNull();
    expect(resolveWechatBridgeLaunch(options({ bridgeUrl: 'http://localhost:8787' }))).toBeNull();
    expect(resolveWechatBridgeLaunch(options({ bridgeUrl: 'https://127.0.0.1:8787' }))).toBeNull();
    expect(resolveWechatBridgeLaunch(options({ bridgeUrl: 'http://127.0.0.1' }))).toBeNull();
    expect(resolveWechatBridgeLaunch(options({ bridgeUrl: 'http://127.0.0.1:8787/prefix' }))).toBeNull();
  });
});
