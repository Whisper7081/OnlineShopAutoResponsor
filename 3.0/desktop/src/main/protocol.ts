import path from 'node:path';

/** app:// 协议下，需要转发到本地后端的路径 */
export function isBackendPath(pathname: string): boolean {
  return pathname === '/healthz' || pathname === '/api' || pathname.startsWith('/api/');
}

/** 密码门是主进程权限边界；解锁前仅允许不含业务数据的健康检查。 */
export function canForwardBackend(pathname: string, unlocked: boolean): boolean {
  return pathname === '/healthz' || unlocked;
}

/**
 * 把 app://desktop/<path> 映射到渲染进程构建产物里的文件；
 * 路径穿越（解析后跑出 rootDir）返回 null。
 */
export function resolveRendererFile(rootDir: string, pathname: string): string | null {
  let decoded: string;
  try {
    decoded = decodeURIComponent(pathname);
  } catch {
    return null;
  }
  const relative = decoded === '/' || decoded === '' ? 'index.html' : decoded.replace(/^\/+/, '');
  const root = path.resolve(rootDir);
  const target = path.resolve(root, relative);
  if (target !== root && !target.startsWith(root + path.sep)) return null;
  return target;
}

/** 生产态 app:// 请求转发到后端的目标地址（只允许回环地址） */
export function backendUrl(port: number, pathname: string, search: string): string {
  return `http://127.0.0.1:${port}${pathname}${search}`;
}

/**
 * 把本地 API token 注入发往后端的请求头。
 * token 只保存在主进程内存中，不进入 renderer、preload、localStorage 或配置文件。
 */
export function withApiToken(init: RequestInit, token: string): RequestInit {
  const headers = new Headers(init.headers ?? {});
  if (token.trim()) headers.set('X-API-Token', token.trim());
  return { ...init, headers };
}
