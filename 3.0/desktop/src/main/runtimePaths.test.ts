import { existsSync, mkdtempSync, mkdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { ensurePackagedDataPaths, resolveBackendLaunchSpec } from './runtimePaths';

describe('resolveBackendLaunchSpec', () => {
  it('开发态使用 uv run uvicorn', () => {
    const spec = resolveBackendLaunchSpec({
      isPackaged: false,
      resourcesPath: '/app/resources',
      serviceDir: '/repo/service',
      port: 10086,
      platform: 'win32',
    });
    expect(spec.command).toBe('uv');
    expect(spec.args).toContain('uvicorn');
    expect(spec.args).toContain('10086');
    expect(spec.cwd).toBe('/repo/service');
  });

  it('打包态在 Windows 上直接拉起 resources/backend/backend.exe', () => {
    const spec = resolveBackendLaunchSpec({
      isPackaged: true,
      resourcesPath: 'C:\\Program Files\\App\\resources',
      serviceDir: '/unused',
      port: 8123,
      platform: 'win32',
    });
    expect(spec.command).toBe(path.join('C:\\Program Files\\App\\resources', 'backend', 'backend.exe'));
    expect(spec.args).toEqual(['--host', '127.0.0.1', '--port', '8123']);
    expect(spec.cwd).toBe(path.join('C:\\Program Files\\App\\resources', 'backend'));
  });
});

describe('ensurePackagedDataPaths', () => {
  let root: string;

  beforeEach(() => {
    root = mkdtempSync(path.join(os.tmpdir(), 'xianyu-pkg-'));
  });

  afterEach(() => {
    rmSync(root, { recursive: true, force: true });
  });

  it('首次启动复制内置 reply-rules.md 到 userData，不覆盖用户已有规则', () => {
    const resourcesPath = path.join(root, 'resources');
    const userDataDir = path.join(root, 'userData');
    mkdirSync(path.join(resourcesPath, 'agent'), { recursive: true });
    writeFileSync(path.join(resourcesPath, 'agent', 'reply-rules.md'), '# 默认规则', 'utf8');

    const env = ensurePackagedDataPaths({ userDataDir, resourcesPath });
    expect(existsSync(env.REPLY_RULES_PATH)).toBe(true);
    expect(readFileSync(env.REPLY_RULES_PATH, 'utf8')).toBe('# 默认规则');
    expect(env.AUDIT_LOG_PATH).toBe(path.join(userDataDir, 'data', 'audit.jsonl'));
    expect(env.TRACE_LOG_PATH).toBe(path.join(userDataDir, 'data', 'traces.jsonl'));
    expect(env.LEARNING_DATA_DIR).toBe(path.join(userDataDir, 'data', 'learning'));

    // 用户自定义修改后再次启动不被覆盖
    writeFileSync(env.REPLY_RULES_PATH, '# 用户自定义规则', 'utf8');
    ensurePackagedDataPaths({ userDataDir, resourcesPath });
    expect(readFileSync(env.REPLY_RULES_PATH, 'utf8')).toBe('# 用户自定义规则');
  });
});
