import { useEffect, useRef } from 'react';

/**
 * 周期轮询（节流）：立即执行一次，之后每 intervalMs 执行；
 * 上一次未完成时跳过本轮，页面不可见时暂停，避免请求堆积与频繁重渲染（AGENTS.md §11.4）。
 * `key` 变化时重新开始（例如切换筛选条件）。
 */
export function usePolling(
  task: (signal: AbortSignal) => Promise<void>,
  intervalMs: number,
  key: string,
): void {
  const taskRef = useRef(task);
  taskRef.current = task;

  useEffect(() => {
    const controller = new AbortController();
    let running = false;

    const tick = async (): Promise<void> => {
      if (running || controller.signal.aborted) return;
      if (typeof document !== 'undefined' && document.visibilityState === 'hidden') return;
      running = true;
      try {
        await taskRef.current(controller.signal);
      } finally {
        running = false;
      }
    };

    void tick();
    const timer = setInterval(() => void tick(), intervalMs);
    return () => {
      controller.abort();
      clearInterval(timer);
    };
  }, [intervalMs, key]);
}
