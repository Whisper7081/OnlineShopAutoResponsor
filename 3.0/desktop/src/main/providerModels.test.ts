import { describe, expect, it, vi } from 'vitest';
import {
  extractModelIds,
  fetchProviderModels,
  type ProviderModelsFetch,
} from './providerModels';

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

describe('extractModelIds', () => {
  it('从 OpenAI data、models 以及顶层数组提取去重后的模型名', () => {
    expect(extractModelIds({ data: [{ id: 'gpt-4o' }, { id: 'gpt-4o-mini' }, { id: 'gpt-4o' }] })).toEqual([
      'gpt-4o',
      'gpt-4o-mini',
    ]);
    expect(extractModelIds({ models: [{ name: 'qwen-plus' }, { model: 'qwen-max' }, '  qwen-plus  '] })).toEqual([
      'qwen-plus',
      'qwen-max',
    ]);
    expect(extractModelIds(['a', { id: 'b' }, { nope: true }, 3, ''])).toEqual(['a', 'b']);
    expect(extractModelIds({ data: 'not-an-array' })).toEqual([]);
    expect(extractModelIds(null)).toEqual([]);
  });
});

describe('fetchProviderModels', () => {
  it('请求 {base_url}/models 并返回可用模型，Authorization 只发给目标端点', async () => {
    const fetchImpl = vi.fn<ProviderModelsFetch>(async () =>
      jsonResponse({ object: 'list', data: [{ id: 'deepseek-chat' }, { id: 'deepseek-reasoner' }] }),
    );

    const result = await fetchProviderModels(
      { baseUrl: 'https://api.example.com/v1/', apiKey: '  sk-draft-key  ' },
      fetchImpl,
    );

    expect(result).toEqual({
      ok: true,
      models: ['deepseek-chat', 'deepseek-reasoner'],
      message: '已获取 2 个模型',
    });
    expect(fetchImpl).toHaveBeenCalledTimes(1);
    expect(fetchImpl).toHaveBeenCalledWith(
      'https://api.example.com/v1/models',
      expect.objectContaining({
        method: 'GET',
        redirect: 'error',
        headers: {
          Authorization: 'Bearer sk-draft-key',
          Accept: 'application/json',
        },
      }),
    );
    const signal = fetchImpl.mock.calls[0][1].signal as AbortSignal;
    expect(signal).toBeInstanceOf(AbortSignal);
  });

  it('容错完整 chat/completions 或 models 地址，兼容 models 数组与对象 name', async () => {
    const fetchImpl = vi.fn<ProviderModelsFetch>(async () =>
      jsonResponse({ models: [{ name: 'provider/model-a' }, { id: 'provider/model-b' }] }),
    );
    for (const baseUrl of [
      'https://api.example.com/v1/chat/completions',
      'https://api.example.com/v1/models/',
    ]) {
      const result = await fetchProviderModels(
        { baseUrl, apiKey: 'sk-key' },
        fetchImpl,
      );
      expect(result.ok).toBe(true);
      expect(result.models).toEqual(['provider/model-a', 'provider/model-b']);
    }
    expect(fetchImpl.mock.calls.map(([url]) => url)).toEqual([
      'https://api.example.com/v1/models',
      'https://api.example.com/v1/models',
    ]);
  });

  it('拒绝空地址、非法协议、内嵌账号密码的地址，以及缺失 API Key 的请求', async () => {
    const fetchImpl = vi.fn<ProviderModelsFetch>();
    for (const baseUrl of [
      '',
      'not a url',
      'file:///C:/models.json',
      'ftp://api.example.com/v1',
      'http://api.example.com/v1',
      'https://user:pass@api.example.com/v1',
    ]) {
      const result = await fetchProviderModels({ baseUrl, apiKey: 'sk-key' }, fetchImpl);
      expect(result.ok).toBe(false);
      expect(result.models).toEqual([]);
    }
    const missingKey = await fetchProviderModels(
      { baseUrl: 'https://api.example.com/v1', apiKey: '   ', apiKeyEnv: 'DS_KEY' },
      fetchImpl,
    );
    expect(missingKey.ok).toBe(false);
    expect(missingKey.message).toContain('DS_KEY');
    expect(fetchImpl).not.toHaveBeenCalled();
  });

  it('鉴权失败、404、限流、服务异常、非 JSON 与空模型列表都返回可读错误且不回显密钥', async () => {
    const cases: Array<[Response, string]> = [
      [jsonResponse({ error: 'unauthorized' }, 401), '鉴权失败'],
      [jsonResponse({ error: 'forbidden' }, 403), '鉴权失败'],
      [jsonResponse({ error: 'not found' }, 404), '不支持 /models'],
      [jsonResponse({ error: 'slow down' }, 429), '频繁'],
      [jsonResponse({ error: 'boom' }, 500), 'HTTP 500'],
      [new Response('<html>bad gateway</html>', { status: 200 }), '无法识别'],
      [jsonResponse({ data: [] }), '没有找到可用模型'],
    ];
    for (const [response, expected] of cases) {
      const fetchImpl = vi.fn<ProviderModelsFetch>(async () => response.clone());
      const result = await fetchProviderModels(
        { baseUrl: 'https://api.example.com/v1', apiKey: 'sk-very-secret' },
        fetchImpl,
      );
      expect(result.ok).toBe(false);
      expect(result.message).toContain(expected);
      expect(JSON.stringify(result)).not.toContain('sk-very-secret');
    }
  });

  it('网络失败与响应体过大返回普通错误，不包含异常原文或 API Key', async () => {
    const throwingFetch = vi.fn<ProviderModelsFetch>(async () => {
      throw new Error('connect failed for Bearer sk-very-secret');
    });
    const network = await fetchProviderModels(
      { baseUrl: 'https://api.example.com/v1', apiKey: 'sk-very-secret' },
      throwingFetch,
    );
    expect(network.ok).toBe(false);
    expect(network.message).toContain('无法连接模型服务');
    expect(JSON.stringify(network)).not.toContain('sk-very-secret');
    expect(JSON.stringify(network)).not.toContain('connect failed');

    const hugeFetch = vi.fn<ProviderModelsFetch>(async () =>
      new Response('x'.repeat(2_000_001), { status: 200 }),
    );
    const huge = await fetchProviderModels(
      { baseUrl: 'https://api.example.com/v1', apiKey: 'sk-very-secret' },
      hugeFetch,
    );
    expect(huge.ok).toBe(false);
    expect(huge.message).toContain('返回内容过大');
  });
});
