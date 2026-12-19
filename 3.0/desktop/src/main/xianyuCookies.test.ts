import { describe, expect, it } from 'vitest';
import { extractXianyuCookieString } from './xianyuCookies';

describe('extractXianyuCookieString', () => {
  it('缺少 unb 或 _m_h5_tk 时返回 null', () => {
    expect(extractXianyuCookieString([{ name: 'unb', value: '12345' }])).toBeNull();
    expect(extractXianyuCookieString([{ name: '_m_h5_tk', value: 'tok_1' }])).toBeNull();
    expect(extractXianyuCookieString([{ name: 'unb', value: ' ' }, { name: '_m_h5_tk', value: 'x' }])).toBeNull();
  });

  it('同时存在 unb 与 _m_h5_tk 时拼接为 "; " 分隔并去重', () => {
    const result = extractXianyuCookieString([
      { name: 'unb', value: '123456' },
      { name: '_m_h5_tk', value: 'abc_123' },
      { name: 'cna', value: 'xyz' },
      { name: 'unb', value: '123456' },
    ]);
    expect(result).toBe('unb=123456; _m_h5_tk=abc_123; cna=xyz');
  });

  it('同名 Cookie 优先保留 goofish.com 而不被 taobao.com 覆盖', () => {
    const result = extractXianyuCookieString([
      { name: 'unb', value: '123456', domain: '.goofish.com' },
      { name: '_m_h5_tk', value: 'goofish_tk', domain: '.goofish.com' },
      { name: '_m_h5_tk', value: 'taobao_tk', domain: '.taobao.com' },
    ]);
    expect(result).toBe('_m_h5_tk=goofish_tk; unb=123456');
  });
});
