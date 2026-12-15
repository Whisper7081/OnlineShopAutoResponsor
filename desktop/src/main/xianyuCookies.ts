export interface CookieLike {
  name: string;
  value: string;
  domain?: string;
}

const REQUIRED_KEYS = ['unb', '_m_h5_tk'] as const;

/**
 * 从登录窗口的 Cookie 列表提取闲鱼登录所需的 Cookie 字符串（"; " 分隔，匹配 pyxianyu 要求）。
 * 只有当 `unb` 与 `_m_h5_tk` 均存在且非空时才返回结果，否则返回 null。
 */
export function extractXianyuCookieString(cookies: readonly CookieLike[]): string | null {
  const byName = new Map<string, string>();
  for (const item of cookies) {
    const name = item.name.trim();
    const value = item.value.trim();
    if (!name || !value) continue;
    byName.set(name, value);
  }
  for (const key of REQUIRED_KEYS) {
    if (!byName.has(key)) return null;
  }
  return Array.from(byName.entries())
    .map(([name, value]) => `${name}=${value}`)
    .join('; ');
}
