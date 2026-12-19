import { describe, expect, it } from 'vitest';
import { buildWechatLoginUrl } from './wechatLogin';

describe('buildWechatLoginUrl', () => {
  it('为本机 HTTP(S) 桥接构造登录页地址并保留基础路径', () => {
    expect(buildWechatLoginUrl('http://127.0.0.1:8787')).toBe(
      'http://127.0.0.1:8787/login',
    );
    expect(buildWechatLoginUrl('https://localhost:8787/bridge/')).toBe(
      'https://localhost:8787/bridge/login',
    );
    expect(buildWechatLoginUrl('http://[::1]:8787')).toBe('http://[::1]:8787/login');
  });

  it('拒绝非本机、非 HTTP(S)、带凭据或附加参数的地址', () => {
    expect(buildWechatLoginUrl('')).toBeNull();
    expect(buildWechatLoginUrl('not-a-url')).toBeNull();
    expect(buildWechatLoginUrl('file:///C:/secret.html')).toBeNull();
    expect(buildWechatLoginUrl('http://192.168.1.2:8787')).toBeNull();
    expect(buildWechatLoginUrl('http://user:pass@127.0.0.1:8787')).toBeNull();
    expect(buildWechatLoginUrl('http://127.0.0.1:8787/?token=secret')).toBeNull();
    expect(buildWechatLoginUrl('http://127.0.0.1:8787/#/login')).toBeNull();
  });
});
