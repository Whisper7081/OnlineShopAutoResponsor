import path from 'node:path';
import { describe, expect, it } from 'vitest';
import {
  backendUrl,
  canForwardBackend,
  isBackendPath,
  resolveRendererFile,
  withApiToken,
} from './protocol';

describe('protocol helpers', () => {
  it('识别需要转发到后端的路径', () => {
    expect(isBackendPath('/healthz')).toBe(true);
    expect(isBackendPath('/api')).toBe(true);
    expect(isBackendPath('/api/sessions')).toBe(true);
    expect(isBackendPath('/api-docs')).toBe(false);
    expect(isBackendPath('/index.html')).toBe(false);
  });

  it('解析渲染产物路径并阻止路径穿越', () => {
    const root = path.resolve('/app/out/renderer');
    expect(resolveRendererFile(root, '/')).toBe(path.join(root, 'index.html'));
    expect(resolveRendererFile(root, '/assets/app.js')).toBe(path.join(root, 'assets', 'app.js'));
    expect(resolveRendererFile(root, '/../../etc/passwd')).toBeNull();
    expect(resolveRendererFile(root, '/%2e%2e/secret')).toBeNull();
    expect(resolveRendererFile(root, '/%E0%A4%A')).toBeNull();
  });

  it('拼接本机回环后端地址', () => {
    expect(backendUrl(10086, '/api/audit', '?limit=50')).toBe('http://127.0.0.1:10086/api/audit?limit=50');
  });

  it('本地 API token 只注入请求头且不覆盖调用方其他请求头', () => {
    const init = withApiToken(
      { method: 'POST', headers: { 'Content-Type': 'application/json' } },
      'secret-token',
    );
    const headers = new Headers(init.headers);
    expect(headers.get('X-API-Token')).toBe('secret-token');
    expect(headers.get('Content-Type')).toBe('application/json');
    expect(init.method).toBe('POST');
    expect(withApiToken({}, '').headers instanceof Headers).toBe(true);
  });

  it('未解锁时仅允许健康检查，锁屏后拒绝业务 API 转发', () => {
    expect(canForwardBackend('/healthz', false)).toBe(true);
    expect(canForwardBackend('/api/sessions', false)).toBe(false);
    expect(canForwardBackend('/api/recovery', false)).toBe(false);
    expect(canForwardBackend('/api/sessions', true)).toBe(true);
    // 锁屏（已解锁后立即锁定）再次拒绝
    expect(canForwardBackend('/api/sessions', false)).toBe(false);
  });
});
