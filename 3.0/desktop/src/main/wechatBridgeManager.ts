import type { WechatBridgeProcessStatus } from '../shared/ipc';
import type { ManagedProcess } from './backend';
import type { WechatBridgeLaunch } from './wechatBridgeLaunch';

export interface WechatBridgeManagerDeps {
  resolveLaunch(): WechatBridgeLaunch | null;
  spawn(launch: WechatBridgeLaunch): ManagedProcess;
  kill(proc: ManagedProcess): Promise<void>;
  probe(port: number): Promise<boolean>;
  sleep(ms: number): Promise<void>;
  now(): Date;
  log(line: string): void;
}

export interface WechatBridgeManagerOptions {
  probeAttempts: number;
  probeIntervalMs: number;
}

export const DEFAULT_WECHAT_BRIDGE_OPTIONS: WechatBridgeManagerOptions = {
  // Wechaty 初始化依赖加载可能需要数秒，给 30 秒探活窗口。
  probeAttempts: 60,
  probeIntervalMs: 500,
};

/**
 * 管理由桌面端启动的独立个人微信桥接进程。
 * 只负责进程生命周期与 HTTP 可达性；登录态/二维码由桥接与后端状态接口提供。
 */
export class WechatBridgeManager {
  private status: WechatBridgeProcessStatus;
  private proc: ManagedProcess | null = null;
  private generation = 0;
  private stopping = false;

  constructor(
    private readonly deps: WechatBridgeManagerDeps,
    private readonly options: WechatBridgeManagerOptions = DEFAULT_WECHAT_BRIDGE_OPTIONS,
  ) {
    this.status = this.makeStatus('stopped', false, null, '个人微信桥接未启动');
  }

  getStatus(): WechatBridgeProcessStatus {
    return { ...this.status };
  }

  /** 启动桥接并等待其本机 HTTP 状态接口可达；重复调用不会重复拉起进程。 */
  async start(): Promise<WechatBridgeProcessStatus> {
    if (this.proc && (this.status.phase === 'starting' || this.status.phase === 'running')) {
      return this.getStatus();
    }
    const launch = this.deps.resolveLaunch();
    if (!launch) {
      this.update(
        'failed',
        false,
        null,
        '无法启动：请先保存本机桥接地址（含端口）和桥接口令，并确认桥接程序存在',
      );
      return this.getStatus();
    }

    const gen = ++this.generation;
    this.stopping = false;
    this.update('starting', true, launch.port, '正在启动个人微信桥接…');

    let proc: ManagedProcess;
    try {
      proc = this.deps.spawn(launch);
    } catch {
      this.update('failed', false, launch.port, '无法启动个人微信桥接进程');
      return this.getStatus();
    }
    this.proc = proc;
    this.deps.log(`[wechat-bridge] 已拉起桥接进程 pid=${proc.pid ?? '?'}`);

    let exited = false;
    proc.onOutput((chunk) => this.deps.log(chunk));
    proc.onExit((code) => {
      exited = true;
      this.deps.log(`[wechat-bridge] 桥接进程退出 code=${code ?? 'null'}`);
      if (gen !== this.generation || this.proc !== proc) return;
      this.proc = null;
      this.update(
        this.stopping ? 'stopped' : 'failed',
        false,
        launch.port,
        this.stopping ? '个人微信桥接已停止' : '个人微信桥接进程已退出，可重新启动',
      );
    });

    for (let attempt = 0; attempt < this.options.probeAttempts; attempt += 1) {
      if (gen !== this.generation) return this.getStatus();
      if (exited) return this.getStatus();
      if (await this.deps.probe(launch.port)) {
        if (gen !== this.generation) return this.getStatus();
        this.update('running', true, launch.port, '个人微信桥接已启动，等待扫码登录或就绪');
        return this.getStatus();
      }
      await this.deps.sleep(this.options.probeIntervalMs);
    }
    if (gen !== this.generation) return this.getStatus();
    this.deps.log('[wechat-bridge] 启动探活超时，结束桥接进程');
    await this.killCurrent();
    this.update('failed', false, launch.port, '个人微信桥接启动超时，请查看桥接日志');
    return this.getStatus();
  }

  async stop(): Promise<WechatBridgeProcessStatus> {
    this.stopping = true;
    this.generation += 1;
    await this.killCurrent();
    this.update('stopped', false, this.status.port, '个人微信桥接已停止');
    this.stopping = false;
    return this.getStatus();
  }

  private async killCurrent(): Promise<void> {
    const proc = this.proc;
    this.proc = null;
    if (!proc) return;
    try {
      await this.deps.kill(proc);
    } catch {
      this.deps.log('[wechat-bridge] 结束桥接进程失败');
    }
  }

  private makeStatus(
    phase: WechatBridgeProcessStatus['phase'],
    managed: boolean,
    port: number | null,
    message: string,
  ): WechatBridgeProcessStatus {
    return {
      phase,
      managed,
      port,
      message,
      updatedAt: this.deps.now().toISOString(),
    };
  }

  private update(
    phase: WechatBridgeProcessStatus['phase'],
    managed: boolean,
    port: number | null,
    message: string,
  ): void {
    this.status = this.makeStatus(phase, managed, port, message);
  }
}
