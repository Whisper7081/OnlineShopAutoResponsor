import { describe, expect, it, vi } from 'vitest';
import { testQqConnection } from './qqTest';

describe('testQqConnection', () => {
  it('缺少凭据时直接返回可读提示', async () => {
    const fetchMock = vi.fn<typeof fetch>();
    const result = await testQqConnection({ appId: '', secret: 's' }, fetchMock);
    expect(result.connected).toBe(false);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it('返回 access_token 时提示连接正常', async () => {
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(
      new Response(JSON.stringify({ access_token: 'tok', expires_in: 7200 }), { status: 200 }),
    );
    const result = await testQqConnection({ appId: '1001', secret: 'sec' }, fetchMock);
    expect(result).toEqual({ connected: true, message: '连接正常' });
  });

  it('401/403 返回鉴权失败且不泄露密钥', async () => {
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(new Response('', { status: 401 }));
    const result = await testQqConnection({ appId: '1001', secret: 'my-secret' }, fetchMock);
    expect(result.connected).toBe(false);
    expect(result.message).toContain('鉴权失败');
    expect(result.message).not.toContain('my-secret');
  });

  it('网络异常返回可读文案', async () => {
    const fetchMock = vi.fn<typeof fetch>().mockRejectedValue(new Error('ECONNREFUSED'));
    const result = await testQqConnection({ appId: '1001', secret: 'sec' }, fetchMock);
    expect(result.connected).toBe(false);
    expect(result.message).toContain('无法连接');
  });

  it('拒绝向非回环 HTTP 地址发送 QQ Secret', async () => {
    const fetchMock = vi.fn<typeof fetch>();
    const result = await testQqConnection(
      { appId: '1001', secret: 'sec', tokenUrl: 'http://attacker.example/token' },
      fetchMock,
    );
    expect(result.connected).toBe(false);
    expect(result.message).toContain('https');
    expect(fetchMock).not.toHaveBeenCalled();
  });
});
