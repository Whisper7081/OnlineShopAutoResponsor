import type { BackendMode, BackendPhase, BackendStatus } from '../shared/ipc';

/** 被管理的子进程的最小接口（便于在测试中替换真实 ChildProcess） */
export interface ManagedProcess {
  readonly pid: number | undefined;
  onExit(listener: (code: number | null) => void): void;
  onOutput(listener: (chunk: string) => void): void;
}

export interface BackendDeps {
  /** 拉起后端子进程 */
  spawn(port: number): ManagedProcess;
  /** 结束子进程及其子树（Windows 下 uv → python 是两层进程） */
  kill(proc: ManagedProcess): Promise<void>;
  /** 探活 /healthz，返回是否健康；不得抛错 */
  probe(port: number): Promise<boolean>;
  sleep(ms: number): Promise<void>;
  now(): Date;
  /** 追加后端日志（stdout/stderr 与生命周期事件） */
  log(line: string): void;
}

export interface BackendOptions {
  port: number;
  /** 探活重试次数（每次间隔 probeIntervalMs） */
  probeAttempts: number;
  probeIntervalMs: number;
}

export const DEFAULT_BACKEND_OPTIONS: Omit<BackendOptions, 'port'> = {
  // 首次启动 uv 可能需要同步环境，给 60 秒
  probeAttempts: 120,
  probeIntervalMs: 500,
};

const MESSAGES = {
  starting: '正在启动本地服务…',
  readyManaged: '本地服务已就绪',
  readyExternal: '已连接到外部启动的本地服务',
  exitedDuringStart: '本地服务启动失败，请查看后端日志',
  probeTimeout: '本地服务启动超时，请查看后端日志',
  spawnFailed: '无法启动本地服务，请确认已安装 uv 并能在 service 目录运行',
  crashed: '本地服务意外退出，可点击「重启后端」',
  externalLost: '无法连接本地服务，请确认后端已启动',
  stopped: '本地服务已停止',
} as const;

/**
 * Python 后端子进程生命周期（AGENTS.md §11.2）：
 * 启动前先探活（端口上已有后端则只连接不管理）→ 拉起 → 重试探活 → 就绪；
 * 退出 / 崩溃时记录原因并通知订阅者，提供 restart()；不静默吞掉。
 */
export class BackendManager {
  private status: BackendStatus;
  private proc: ManagedProcess | null = null;
  private readonly listeners = new Set<(status: BackendStatus) => void>();
  /** 每次 start 递增，用于让过期的启动流程 / 退出回调失效 */
  private generation = 0;
  private stopping = false;

  constructor(
    private readonly deps: BackendDeps,
    private readonly options: BackendOptions,
  ) {
    this.status = this.makeStatus('stopped', null, MESSAGES.stopped, null);
  }

  getStatus(): BackendStatus {
    return this.status;
  }

  onChange(listener: (status: BackendStatus) => void): () => void {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  }

  async start(): Promise<BackendStatus> {
    const gen = ++this.generation;
    this.stopping = false;
    this.update('starting', null, MESSAGES.starting, null);

    if (await this.deps.probe(this.options.port)) {
      if (gen !== this.generation) return this.status;
      this.deps.log(`[desktop] 端口 ${this.options.port} 已有健康的后端，按外部模式连接`);
      this.update('ready', 'external', MESSAGES.readyExternal, null);
      return this.status;
    }

    let proc: ManagedProcess;
    try {
      proc = this.deps.spawn(this.options.port);
    } catch (error) {
      this.deps.log(`[desktop] 启动子进程失败: ${describe(error)}`);
      this.update('failed', 'managed', MESSAGES.spawnFailed, null);
      return this.status;
    }
    this.proc = proc;
    this.deps.log(`[desktop] 已拉起后端子进程 pid=${proc.pid ?? '?'}`);

    let exited = false;
    let exitCode: number | null = null;
    proc.onOutput((chunk) => this.deps.log(chunk));
    proc.onExit((code) => {
      exited = true;
      exitCode = code;
      this.deps.log(`[desktop] 后端子进程退出 code=${code ?? 'null'}`);
      if (gen !== this.generation || this.proc !== proc) return;
      this.proc = null;
      if (this.stopping) {
        this.update('stopped', 'managed', MESSAGES.stopped, code);
      } else if (this.status.phase === 'ready') {
        this.update('crashed', 'managed', MESSAGES.crashed, code);
      }
      // starting 阶段的退出由下面的探活循环处理
    });

    for (let attempt = 0; attempt < this.options.probeAttempts; attempt += 1) {
      if (gen !== this.generation) return this.status;
      if (exited) {
        this.update('failed', 'managed', MESSAGES.exitedDuringStart, exitCode);
        return this.status;
      }
      if (await this.deps.probe(this.options.port)) {
        if (gen !== this.generation) return this.status;
        this.update('ready', 'managed', MESSAGES.readyManaged, null);
        return this.status;
      }
      await this.deps.sleep(this.options.probeIntervalMs);
    }

    if (gen !== this.generation) return this.status;
    this.deps.log('[desktop] 探活超时，结束子进程');
    await this.killCurrent();
    this.update('failed', 'managed', MESSAGES.probeTimeout, null);
    return this.status;
  }

  /** 外部模式下无法重启他人进程：重新探活；托管模式下先结束再拉起 */
  async restart(): Promise<BackendStatus> {
    this.deps.log('[desktop] 收到重启请求');
    this.generation += 1;
    await this.killCurrent();
    return this.start();
  }

  async stop(): Promise<void> {
    this.stopping = true;
    this.generation += 1;
    await this.killCurrent();
    this.update('stopped', this.status.mode, MESSAGES.stopped, this.status.exitCode);
  }

  /** 外部模式下定期调用：外部后端消失时把状态改成 crashed，提示用户 */
  async recheckExternal(): Promise<void> {
    if (this.status.mode !== 'external') return;
    const healthy = await this.deps.probe(this.options.port);
    if (!healthy && this.status.phase === 'ready') {
      this.update('crashed', 'external', MESSAGES.externalLost, null);
    } else if (healthy && this.status.phase === 'crashed') {
      this.update('ready', 'external', MESSAGES.readyExternal, null);
    }
  }

  private async killCurrent(): Promise<void> {
    const proc = this.proc;
    this.proc = null;
    if (proc) {
      try {
        await this.deps.kill(proc);
      } catch (error) {
        this.deps.log(`[desktop] 结束子进程失败: ${describe(error)}`);
      }
    }
  }

  private update(
    phase: BackendPhase,
    mode: BackendMode | null,
    message: string,
    exitCode: number | null,
  ): void {
    this.status = this.makeStatus(phase, mode, message, exitCode);
    for (const listener of this.listeners) listener(this.status);
  }

  private makeStatus(
    phase: BackendPhase,
    mode: BackendMode | null,
    message: string,
    exitCode: number | null,
  ): BackendStatus {
    return {
      phase,
      mode,
      port: this.options.port,
      message,
      exitCode,
      updatedAt: this.deps.now().toISOString(),
    };
  }
}

function describe(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}
