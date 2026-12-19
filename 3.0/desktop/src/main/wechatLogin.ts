const LOOPBACK_HOSTS = new Set(['127.0.0.1', 'localhost', '[::1]']);

/**
 * 只为本机个人微信桥接构造扫码登录页地址。
 * 口令、二维码都不进入链接；主进程仅把该地址交给系统浏览器。
 */
export function parseLoopbackWechatBridgeUrl(rawBaseUrl: string): URL | null {
  const value = rawBaseUrl.trim();
  if (!value) return null;

  let parsed: URL;
  try {
    parsed = new URL(value);
  } catch {
    return null;
  }
  if (
    (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') ||
    !LOOPBACK_HOSTS.has(parsed.hostname) ||
    parsed.username ||
    parsed.password ||
    parsed.search ||
    parsed.hash
  ) {
    return null;
  }
  return parsed;
}

export function buildWechatLoginUrl(rawBaseUrl: string): string | null {
  const parsed = parseLoopbackWechatBridgeUrl(rawBaseUrl);
  if (!parsed) return null;
  const basePath = parsed.pathname.replace(/\/+$/, '');
  return `${parsed.origin}${basePath}/login`;
}
