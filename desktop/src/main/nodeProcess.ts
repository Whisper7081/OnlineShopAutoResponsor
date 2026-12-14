import { spawn as spawnChild, type ChildProcess } from 'node:child_process';
import { createWriteStream, mkdirSync, type WriteStream } from 'node:fs';
import path from 'node:path';
import type { BackendDeps, ManagedProcess } from './backend';

/** 真实子进程适配：`uv run uvicorn main:app --host 127.0.0.1 --port <port>`（AGENTS.md §11.2） */
export function createNodeBackendDeps(
  serviceDir: string,
  logFile: string,
  getExtraEnv: () => Record<string, string> = () => ({}),
): BackendDeps {
  mkdirSync(path.dirname(logFile), { recursive: true });
  const logStream: WriteStream = createWriteStream(logFile, { flags: 'a', encoding: 'utf8' });

  const handles = new WeakMap<ManagedProcess, ChildProcess>();

  return {
    spawn(port: number): ManagedProcess {
      // 主进程把 config.json + safeStorage 解密后的值在内存中作为环境变量注入（AGENTS.md §12）
      const extraEnv = getExtraEnv();
      const child = spawnChild(
        'uv',
        ['run', 'uvicorn', 'main:app', '--host', '127.0.0.1', '--port', String(port)],
        {
          cwd: serviceDir,
          env: { ...process.env, ...extraEnv, PYTHONIOENCODING: 'utf-8', PYTHONUNBUFFERED: '1' },
          windowsHide: true,
          shell: false,
        },
      );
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
          // ENOENT 等启动错误不会触发 exit，按退出处理
          child.once('error', () => fire(null));
        },
        onOutput(listener) {
          child.stdout?.setEncoding('utf8');
          child.stderr?.setEncoding('utf8');
          child.stdout?.on('data', (chunk: string) => listener(chunk));
          child.stderr?.on('data', (chunk: string) => listener(chunk));
          child.on('error', (error) => listener(`[desktop] 子进程错误: ${error.message}\n`));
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
        // uv 会再拉起 python，需要结束整棵进程树
        spawnChild('taskkill', ['/pid', String(child.pid), '/T', '/F'], { windowsHide: true });
      } else {
        child.kill('SIGTERM');
      }
      await exited;
    },

    async probe(port: number): Promise<boolean> {
      try {
        const response = await fetch(`http://127.0.0.1:${port}/healthz`, {
          signal: AbortSignal.timeout(1500),
        });
        if (!response.ok) return false;
        const body: unknown = await response.json();
        return typeof body === 'object' && body !== null && 'status' in body && body.status === 'ok';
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
