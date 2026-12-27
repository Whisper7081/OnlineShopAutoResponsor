import { renderHook } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { usePolling } from './usePolling';

describe('usePolling', () => {
  afterEach(() => {
    vi.useRealTimers();
  });

  it('立即执行并按间隔轮询；上一轮未完成时跳过', async () => {
    vi.useFakeTimers();
    let resolveFirst: () => void = () => undefined;
    const task = vi
      .fn<(signal: AbortSignal) => Promise<void>>()
      .mockImplementationOnce(() => new Promise<void>((resolve) => (resolveFirst = resolve)))
      .mockResolvedValue(undefined);

    const { unmount } = renderHook(() => usePolling(task, 1000, 'k'));
    expect(task).toHaveBeenCalledTimes(1);

    // 第一轮未完成，到点也不再发起
    await vi.advanceTimersByTimeAsync(1000);
    expect(task).toHaveBeenCalledTimes(1);

    resolveFirst();
    await vi.advanceTimersByTimeAsync(1000);
    expect(task).toHaveBeenCalledTimes(2);

    unmount();
    await vi.advanceTimersByTimeAsync(3000);
    expect(task).toHaveBeenCalledTimes(2);
  });

  it('卸载时取消进行中的请求', () => {
    let captured: AbortSignal | null = null;
    const task = vi.fn((signal: AbortSignal) => {
      captured = signal;
      return new Promise<void>(() => undefined);
    });
    const { unmount } = renderHook(() => usePolling(task, 1000, 'k'));
    unmount();
    expect(captured).not.toBeNull();
    expect((captured as unknown as AbortSignal).aborted).toBe(true);
  });
});
