import { describe, expect, it, vi } from 'vitest';
import { BackendManager, type BackendDeps, type ManagedProcess } from './backend';

interface FakeProcess extends ManagedProcess {
  emitExit(code: number | null): void;
  emitOutput(chunk: string): void;
}

function createFakeProcess(pid = 1234): FakeProcess {
  let exitListener: ((code: number | null) => void) | null = null;
  let outputListener: ((chunk: string) => void) | null = null;
  return {
    pid,
    onExit(listener) {
      exitListener = listener;
    },
    onOutput(listener) {
      outputListener = listener;
    },
    emitExit(code) {
      exitListener?.(code);
    },
    emitOutput(chunk) {
      outputListener?.(chunk);
    },
  };
}

function createDeps(overrides: Partial<BackendDeps> = {}) {
  const logs: string[] = [];
  const proc = createFakeProcess();
  const deps: BackendDeps = {
    spawn: vi.fn(() => proc),
    kill: vi.fn(async () => undefined),
    probe: vi.fn(async () => false),
    sleep: vi.fn(async () => undefined),
    now: () => new Date('2026-12-14T12:00:00Z'),
    log: (line) => logs.push(line),
    ...overrides,
  };
  return { deps, proc, logs };
}

describe('BackendManager', () => {
  it('端口已有健康后端时进入 external 模式且不拉起子进程', async () => {
    const { deps } = createDeps({ probe: vi.fn(async () => true) });
    const manager = new BackendManager(deps, { port: 10086, probeAttempts: 3, probeIntervalMs: 10 });

    const status = await manager.start();
    expect(status.phase).toBe('ready');
    expect(status.mode).toBe('external');
    expect(deps.spawn).not.toHaveBeenCalled();
  });

  it('拉起子进程并探活重试成功后进入 ready', async () => {
    const probe = vi
      .fn<() => Promise<boolean>>()
      .mockResolvedValueOnce(false) // 启动前检查
      .mockResolvedValueOnce(false) // 第 1 次探活
      .mockResolvedValueOnce(true); // 第 2 次探活
    const { deps } = createDeps({ probe });
    const manager = new BackendManager(deps, { port: 10086, probeAttempts: 5, probeIntervalMs: 10 });
    const phases: string[] = [];
    manager.onChange((s) => phases.push(s.phase));

    const status = await manager.start();
    expect(status.phase).toBe('ready');
    expect(status.mode).toBe('managed');
    expect(phases).toEqual(['starting', 'ready']);
    expect(deps.spawn).toHaveBeenCalledWith(10086);
  });

  it('启动阶段子进程退出时标记 failed 并记录退出码', async () => {
    const proc = createFakeProcess();
    const probe = vi.fn(async () => false);
    const sleep = vi.fn(async () => {
      proc.emitExit(2);
    });
    const { deps } = createDeps({ spawn: vi.fn(() => proc), probe, sleep });
    const manager = new BackendManager(deps, { port: 10086, probeAttempts: 5, probeIntervalMs: 10 });

    const status = await manager.start();
    expect(status.phase).toBe('failed');
    expect(status.exitCode).toBe(2);
  });

  it('探活超时时杀掉子进程并标记 failed', async () => {
    const { deps, proc } = createDeps({ probe: vi.fn(async () => false) });
    const manager = new BackendManager(deps, { port: 10086, probeAttempts: 2, probeIntervalMs: 10 });

    const status = await manager.start();
    expect(status.phase).toBe('failed');
    expect(deps.kill).toHaveBeenCalledWith(proc);
  });

  it('spawn 抛错时标记 failed 且不向上抛', async () => {
    const { deps } = createDeps({
      spawn: vi.fn(() => {
        throw new Error('ENOENT');
      }),
    });
    const manager = new BackendManager(deps, { port: 10086, probeAttempts: 2, probeIntervalMs: 10 });

    const status = await manager.start();
    expect(status.phase).toBe('failed');
  });

  it('运行中子进程意外退出通知 crashed', async () => {
    const probe = vi
      .fn<() => Promise<boolean>>()
      .mockResolvedValueOnce(false)
      .mockResolvedValueOnce(true);
    const { deps, proc } = createDeps({ probe });
    const manager = new BackendManager(deps, { port: 10086, probeAttempts: 3, probeIntervalMs: 10 });

    await manager.start();
    proc.emitExit(137);
    expect(manager.getStatus().phase).toBe('crashed');
    expect(manager.getStatus().exitCode).toBe(137);
  });

  it('restart 先 kill 旧进程再重新拉起', async () => {
    const first = createFakeProcess(101);
    const second = createFakeProcess(202);
    const spawn = vi.fn().mockReturnValueOnce(first).mockReturnValueOnce(second);
    const probe = vi
      .fn<() => Promise<boolean>>()
      .mockResolvedValueOnce(false)
      .mockResolvedValueOnce(true)
      .mockResolvedValueOnce(false)
      .mockResolvedValueOnce(true);
    const { deps } = createDeps({ spawn, probe });
    const manager = new BackendManager(deps, { port: 10086, probeAttempts: 3, probeIntervalMs: 10 });

    await manager.start();
    const restarted = await manager.restart();
    expect(deps.kill).toHaveBeenCalledWith(first);
    expect(spawn).toHaveBeenCalledTimes(2);
    expect(restarted.phase).toBe('ready');
  });

  it('stop 主动结束子进程并标记 stopped', async () => {
    const probe = vi
      .fn<() => Promise<boolean>>()
      .mockResolvedValueOnce(false)
      .mockResolvedValueOnce(true);
    const { deps, proc } = createDeps({ probe });
    const manager = new BackendManager(deps, { port: 10086, probeAttempts: 3, probeIntervalMs: 10 });

    await manager.start();
    await manager.stop();
    expect(deps.kill).toHaveBeenCalledWith(proc);
    expect(manager.getStatus().phase).toBe('stopped');
  });

  it('external 模式下外部服务消失与恢复由 recheckExternal 感知', async () => {
    const probe = vi
      .fn<() => Promise<boolean>>()
      .mockResolvedValueOnce(true)
      .mockResolvedValueOnce(false)
      .mockResolvedValueOnce(true);
    const { deps } = createDeps({ probe });
    const manager = new BackendManager(deps, { port: 10086, probeAttempts: 2, probeIntervalMs: 10 });

    await manager.start();
    await manager.recheckExternal();
    expect(manager.getStatus().phase).toBe('crashed');
    await manager.recheckExternal();
    expect(manager.getStatus().phase).toBe('ready');
  });
});
