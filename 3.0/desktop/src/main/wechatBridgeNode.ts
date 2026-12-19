import { spawn as spawnChild, type ChildProcess } from 'node:child_process';
import { createWriteStream, mkdirSync, type WriteStream } from 'node:fs';
import path from 'node:path';
import type { ManagedProcess } from './backend';
import type { WechatBridgeManagerDeps } from './wechatBridgeManager';
import type { WechatBridgeLaunch } from './wechatBridgeLaunch';

/** 真实桥接子进程适配：用 Electron 自带 Node 运行独立 bridge.mjs，登录态放在 userData。 */
export function createNodeWechatBridgeDeps(
  resolveLaunch: () => WechatBridgeLaunch | null,
  logFile: string,
): WechatBridgeManagerDeps {
  mkdirSync(path.dirname(logFile), { recursive: true });
  const logStream: WriteStream = createWriteStream(logFile, {
    flags: 'a',
    encoding: 'utf8',
  });
  const handles = new WeakMap<ManagedProcess, ChildProcess>();

  return {
    resolveLaunch,
    spawn(launch): ManagedProcess {
      mkdirSync(launch.spec.cwd, { recursive: true });
      const child = spawnChild(launch.spec.command, launch.spec.args, {
        cwd: launch.spec.cwd,
        env: launch.env,
        windowsHide: true,
        shell: false,
      });
      const managed: ManagedProcess = {
        pid: child.pid,
        onExit(listener) {
          let fired = false;
          const fire = (code: number | null): void => {
            if (fired) return;
            fired = true;
            listener(code);
          };
          child.once('exit', (code) => fire(code));
          child.once('error', () => fire(null));
        },
        onOutput(listener) {
          child.stdout?.setEncoding('utf8');
          child.stderr?.setEncoding('utf8');
          child.stdout?.on('data', (chunk: string) => listener(chunk));
          child.stderr?.on('data', (chunk: string) => listener(chunk));
          child.on('error', (error) => listener(`[wechat-bridge] 子进程错误: ${error.message}\n`));
        },
      };
      handles.set(managed, child);
      return managed;
    },

    async kill(proc: ManagedProcess): Promise<void> {
      const child = handles.get(proc);
      if (!child || child.exitCode !== null || child.pid === undefined) return;
      const exited = new Promise<void>((resolve) => {
        child.once('exit', () => resolve());
        setTimeout(resolve, 5000);
      });
      if (process.platform === 'win32') {
        spawnChild('taskkill', ['/pid', String(child.pid), '/T', '/F'], { windowsHide: true });
      } else {
        child.kill('SIGTERM');
      }
      await exited;
    },

    async probe(port: number): Promise<boolean> {
      try {
        const response = await fetch(`http://127.0.0.1:${port}/status`, {
          signal: AbortSignal.timeout(1500),
        });
        if (!response.ok) return false;
        const body: unknown = await response.json();
        return typeof body === 'object' && body !== null && 'ok' in body && body.ok === true;
      } catch {
        return false;
      }
    },

    sleep: (ms: number) => new Promise((resolve) => setTimeout(resolve, ms)),
    now: () => new Date(),
    log(line: string): void {
      const text = line.endsWith('\n') ? line : `${line}\n`;
      logStream.write(`${new Date().toISOString()} ${text}`);
    },
  };
}
