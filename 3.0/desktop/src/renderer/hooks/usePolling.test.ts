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

  it('页面隐藏时暂停轮询，恢复可见后继续', async () => {
    vi.useFakeTimers();
    let visibility: DocumentVisibilityState = 'hidden';
    Object.defineProperty(document, 'visibilityState', {
      configurable: true,
      get: () => visibility,
    });
    const task = vi.fn<(signal: AbortSignal) => Promise<void>>().mockResolvedValue(undefined);
    const { unmount } = renderHook(() => usePolling(task, 1000, 'visible'));
    expect(task).not.toHaveBeenCalled();

    visibility = 'visible';
    await vi.advanceTimersByTimeAsync(1000);
    expect(task).toHaveBeenCalledTimes(1);

    visibility = 'hidden';
    await vi.advanceTimersByTimeAsync(2000);
    expect(task).toHaveBeenCalledTimes(1);

    unmount();
    // 恢复原型上的默认实现，避免影响后续用例
    delete (document as unknown as { visibilityState?: unknown }).visibilityState;
  });

  it('任务抛错后指数退避，成功后恢复原间隔', async () => {
    vi.useFakeTimers();
    let releaseFirst: () => void = () => undefined;
    const task = vi
      .fn<(signal: AbortSignal) => Promise<void>>()
      .mockImplementationOnce(
        () =>
          new Promise<void>((_resolve, reject) => {
            releaseFirst = () => reject(new Error('boom'));
          }),
      )
      .mockRejectedValueOnce(new Error('boom'))
      .mockResolvedValue(undefined);
    const { unmount } = renderHook(() => usePolling(task, 1000, 'backoff'));
    expect(task).toHaveBeenCalledTimes(1);
    releaseFirst();
    await vi.advanceTimersByTimeAsync(0);

    // 第一次失败后等待 2 倍间隔
    await vi.advanceTimersByTimeAsync(1999);
    expect(task).toHaveBeenCalledTimes(1);
    await vi.advanceTimersByTimeAsync(1);
    expect(task).toHaveBeenCalledTimes(2);

    // 第二次失败后等待 4 倍间隔
    await vi.advanceTimersByTimeAsync(3999);
    expect(task).toHaveBeenCalledTimes(2);
    await vi.advanceTimersByTimeAsync(1);
    expect(task).toHaveBeenCalledTimes(3);

    // 成功后回到原间隔
    await vi.advanceTimersByTimeAsync(1000);
    expect(task).toHaveBeenCalledTimes(4);
    unmount();
  });
});
