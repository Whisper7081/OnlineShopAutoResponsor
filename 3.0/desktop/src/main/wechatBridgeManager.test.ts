import { describe, expect, it, vi } from 'vitest';
import type { ManagedProcess } from './backend';
import type { WechatBridgeLaunch } from './wechatBridgeLaunch';
import { WechatBridgeManager, type WechatBridgeManagerDeps } from './wechatBridgeManager';

const LAUNCH: WechatBridgeLaunch = {
  spec: { command: 'electron.exe', args: ['bridge.mjs'], cwd: 'C:/userData/wechat-bridge' },
  port: 8787,
  env: { WECHAT_BRIDGE_TOKEN: 'must-not-log' },
};

interface FakeProc extends ManagedProcess {
  exit(code: number | null): void;
  output(text: string): void;
}

function createFakeProc(): FakeProc {
  const exitListeners: Array<(code: number | null) => void> = [];
  const outputListeners: Array<(chunk: string) => void> = [];
  return {
    pid: 321,
    onExit(listener) {
      exitListeners.push(listener);
    },
    onOutput(listener) {
      outputListeners.push(listener);
    },
    exit(code) {
      for (const listener of exitListeners) listener(code);
    },
    output(text) {
      for (const listener of outputListeners) listener(text);
    },
  };
}

function createDeps(overrides: Partial<WechatBridgeManagerDeps> = {}) {
  const proc = createFakeProc();
  const probe = vi.fn<WechatBridgeManagerDeps['probe']>(async () => true);
  const log = vi.fn<WechatBridgeManagerDeps['log']>();
  const deps: WechatBridgeManagerDeps = {
    resolveLaunch: vi.fn(() => LAUNCH),
    spawn: vi.fn(() => proc),
    kill: vi.fn(async () => proc.exit(0)),
    probe,
    sleep: vi.fn(async () => undefined),
    now: () => new Date('2026-12-20T00:00:00.000Z'),
    log,
    ...overrides,
  };
  const manager = new WechatBridgeManager(deps, { probeAttempts: 2, probeIntervalMs: 1 });
  return { manager, deps, proc, probe, log };
}

describe('WechatBridgeManager', () => {
  it('启动桥接时等待状态接口可达、不重复拉起，停止后回到 stopped', async () => {
    const { manager, deps, probe, proc, log } = createDeps();
    probe.mockResolvedValueOnce(false).mockResolvedValueOnce(true);

    const starting = await manager.start();
    expect(starting.phase).toBe('running');
    expect(starting.managed).toBe(true);
    expect(starting.port).toBe(8787);
    expect(deps.spawn).toHaveBeenCalledTimes(1);
    expect(probe).toHaveBeenCalledTimes(2);
    expect(deps.kill).not.toHaveBeenCalled();

    await manager.start();
    expect(deps.spawn).toHaveBeenCalledTimes(1);

    const stopped = await manager.stop();
    expect(stopped.phase).toBe('stopped');
    expect(stopped.managed).toBe(false);
    expect(deps.kill).toHaveBeenCalledTimes(1);
    expect(JSON.stringify(log.mock.calls)).not.toContain('must-not-log');
    proc.exit(0);
    expect(manager.getStatus().phase).toBe('stopped');
  });

  it('缺少可托管配置时直接失败且不拉起子进程', async () => {
    const { manager, deps } = createDeps({ resolveLaunch: vi.fn(() => null) });
    const status = await manager.start();
    expect(status.phase).toBe('failed');
    expect(status.managed).toBe(false);
    expect(deps.spawn).not.toHaveBeenCalled();
  });

  it('探活超时后结束子进程并标记 failed', async () => {
    const { manager, deps, probe, proc } = createDeps();
    probe.mockResolvedValue(false);
    const status = await manager.start();
    expect(status.phase).toBe('failed');
    expect(probe).toHaveBeenCalledTimes(2);
    expect(deps.kill).toHaveBeenCalledTimes(1);
    expect(proc.pid).toBe(321);
  });

  it('进程启动后意外退出会把运行状态改为 failed', async () => {
    const { manager, proc } = createDeps();
    expect((await manager.start()).phase).toBe('running');
    proc.exit(1);
    const status = manager.getStatus();
    expect(status.phase).toBe('failed');
    expect(status.message).toContain('已退出');
  });
});
