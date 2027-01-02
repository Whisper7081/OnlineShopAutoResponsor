import { describe, expect, it } from 'vitest';
import { captureXianyuCookieString, extractXianyuCookieString } from './xianyuCookies';

describe('extractXianyuCookieString', () => {
  it('缺少 unb 或 _m_h5_tk 时返回 null', () => {
    expect(extractXianyuCookieString([{ name: 'unb', value: '12345' }])).toBeNull();
    expect(extractXianyuCookieString([{ name: '_m_h5_tk', value: 'tok_1' }])).toBeNull();
    expect(
      extractXianyuCookieString([
        { name: 'unb', value: ' ' },
        { name: '_m_h5_tk', value: 'x' },
      ]),
    ).toBeNull();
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

it('合并两站点独有字段并优先使用根域值', () => {
  const result = extractXianyuCookieString([
    { name: 'unb', value: 'test', domain: 'www.goofish.com' },
    { name: '_m_h5_tk', value: 'root', domain: '.goofish.com' },
    { name: '_m_h5_tk', value: 'web', domain: 'www.goofish.com' },
    { name: 'extra', value: 'api', domain: 'h5api.m.goofish.com' },
  ]);
  expect(result).toBe('unb=test; _m_h5_tk=root; extra=api');
});

it('从网页与 API 域合并读取，保留仅网页可见的账号字段', async () => {
  const urls: string[] = [];
  const result = await captureXianyuCookieString({
    async get({ url }) {
      urls.push(url);
      return url === 'https://www.goofish.com/'
        ? [{ name: 'unb', value: 'test-account', domain: 'www.goofish.com' }]
        : [{ name: '_m_h5_tk', value: 'test-token', domain: '.goofish.com' }];
    },
  });
  expect(urls).toEqual(['https://h5api.m.goofish.com/', 'https://www.goofish.com/']);
  expect(result).toBe('unb=test-account; _m_h5_tk=test-token');
});

it('任一站点读取失败时不提交不完整凭据', async () => {
  await expect(
    captureXianyuCookieString({
      async get() {
        throw new Error('read failed');
      },
    }),
  ).rejects.toThrow('read failed');
});
