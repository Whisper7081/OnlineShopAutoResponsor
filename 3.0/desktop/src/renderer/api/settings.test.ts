import { afterEach, describe, expect, it, vi } from 'vitest';
import { switchLlmProvider, testLlmProvider } from './settings';

describe('settings API client', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('posts single-provider connectivity tests and switches to the implemented routes', async () => {
    const fetchSpy = vi
      .spyOn(globalThis, 'fetch')
      .mockImplementation(() => Promise.resolve(new Response(JSON.stringify({ ok: true }))));

    await testLlmProvider('deepseek');
    expect(fetchSpy).toHaveBeenLastCalledWith(
      '/api/llm/test',
      expect.objectContaining({
        method: 'POST',
        body: JSON.stringify({ name: 'deepseek' }),
      }),
    );

    await switchLlmProvider('qwen');
    expect(fetchSpy).toHaveBeenLastCalledWith(
      '/api/llm/switch',
      expect.objectContaining({
        method: 'POST',
        body: JSON.stringify({ name: 'qwen' }),
      }),
    );
  });
});
