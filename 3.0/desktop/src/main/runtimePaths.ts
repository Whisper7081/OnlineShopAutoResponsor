import { copyFileSync, existsSync, mkdirSync } from 'node:fs';
import path from 'node:path';

export interface BackendLaunchSpec {
  command: string;
  args: string[];
  cwd: string;
}

/**
 * 解析后端启动命令（开发态 vs 打包态）：
 * - 打包态：直接拉起安装包 `resources/backend/backend.exe`，不依赖用户电脑装 Python / uv；
 * - 开发态：调用 `uv run uvicorn main:app`。
 */
export function resolveBackendLaunchSpec(options: {
  isPackaged: boolean;
  resourcesPath: string;
  serviceDir: string;
  port: number;
  platform?: NodeJS.Platform;
}): BackendLaunchSpec {
  const platform = options.platform ?? process.platform;
  if (options.isPackaged) {
    const backendDir = path.join(options.resourcesPath, 'backend');
    const binaryName = platform === 'win32' ? 'backend.exe' : 'backend';
    return {
      command: path.join(backendDir, binaryName),
      args: ['--host', '127.0.0.1', '--port', String(options.port)],
      cwd: backendDir,
    };
  }
  return {
    command: 'uv',
    args: ['run', 'uvicorn', 'main:app', '--host', '127.0.0.1', '--port', String(options.port)],
    cwd: options.serviceDir,
  };
}

/**
 * 打包态下安装目录（如 Program Files）通常只读：
 * 首次启动将内置的 `agent/reply-rules.md` 复制到可写的 `userData`，
 * 并返回注入给 `backend.exe` 的路径环境变量。
 */
export function ensurePackagedDataPaths(options: {
  userDataDir: string;
  resourcesPath: string;
}): Record<string, string> {
  const agentDir = path.join(options.userDataDir, 'agent');
  const dataDir = path.join(options.userDataDir, 'data');
  const learningDir = path.join(dataDir, 'learning');
  const itemsDir = path.join(dataDir, 'items');
  mkdirSync(agentDir, { recursive: true });
  mkdirSync(learningDir, { recursive: true });
  mkdirSync(itemsDir, { recursive: true });

  const userRulesPath = path.join(agentDir, 'reply-rules.md');
  const bundledRulesPath = path.join(options.resourcesPath, 'agent', 'reply-rules.md');
  if (!existsSync(userRulesPath) && existsSync(bundledRulesPath)) {
    copyFileSync(bundledRulesPath, userRulesPath);
  }

  return {
    REPLY_RULES_PATH: userRulesPath,
    AUDIT_LOG_PATH: path.join(dataDir, 'audit.jsonl'),
    TRACE_LOG_PATH: path.join(dataDir, 'traces.jsonl'),
    LEARNING_DATA_DIR: learningDir,
    ITEMS_DATA_DIR: itemsDir,
  };
}
