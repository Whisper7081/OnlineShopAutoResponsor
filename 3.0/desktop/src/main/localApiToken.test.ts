import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, expect, it } from 'vitest';

describe('桌面主进程本地 API token', () => {
  const source = readFileSync(resolve(__dirname, 'index.ts'), 'utf8');

  it('未注入时随机生成 32 字节十六进制 token，注入时复用外部后端 token', () => {
    expect(source).toContain("process.env.LOCAL_API_TOKEN?.trim() || randomBytes(32).toString('hex')");
    expect(source).toContain("LOCAL_API_TOKEN: localApiToken");
  });

  it('开发态关闭本地 API 鉴权（未改 Vite 代理），打包态保持鉴权', () => {
    expect(source).toContain("...(devServerUrl ? { LOCAL_API_AUTH_ENABLED: 'false' } : {})");
    expect(source).not.toContain("if (devServerUrl) process.env.LOCAL_API_TOKEN");
  });
});
