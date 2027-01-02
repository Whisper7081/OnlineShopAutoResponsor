export interface CookieLike {
  name: string;
  value: string;
  domain?: string;
}

const REQUIRED_KEYS = ['unb', '_m_h5_tk'] as const;

function domainPriority(domain: string | undefined): number {
  const normalized = (domain ?? '').toLowerCase();
  if (normalized === '.goofish.com') return 3;
  if (normalized === 'goofish.com' || normalized.endsWith('.goofish.com')) return 2;
  if (normalized === 'taobao.com' || normalized.endsWith('.taobao.com')) return 1;
  return 0;
}

/** 从两个官方站点读取同一临时会话，补齐仅网页域可见的登录字段。 */
export async function captureXianyuCookieString(jar: {
  get(filter: { url: string }): Promise<CookieLike[]>;
}): Promise<string | null> {
  const [api, web] = await Promise.all([
    jar.get({ url: 'https://h5api.m.goofish.com/' }),
    jar.get({ url: 'https://www.goofish.com/' }),
  ]);
  return extractXianyuCookieString([...web, ...api]);
}

/**
 * 从登录窗口的 Cookie 列表提取闲鱼登录所需的 Cookie 字符串（"; " 分隔，匹配 pyxianyu 要求）。
 * - 优先保留 `.goofish.com` 域名的同名键（根域高于网页/API 子域，防止被 `.taobao.com` 的 `_m_h5_tk` 覆盖）；
 * - 只有当 `unb` 与 `_m_h5_tk` 均存在且非空时才返回结果，否则返回 null。
 */
export function extractXianyuCookieString(cookies: readonly CookieLike[]): string | null {
  // 按域名优先级升序遍历：根域 > 闲鱼子域 > 淘宝域；同级后者覆盖前者。
  const ordered = [...cookies].sort((a, b) => domainPriority(a.domain) - domainPriority(b.domain));
  const byName = new Map<string, string>();
  for (const item of ordered) {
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
