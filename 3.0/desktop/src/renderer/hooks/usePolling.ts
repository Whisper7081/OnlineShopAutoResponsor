import { useEffect, useRef } from 'react';

/** 连续失败时单次等待上限，避免后端故障时高频轮询。 */
export const MAX_POLL_BACKOFF_MS = 60_000;

/**
 * 周期轮询（节流）：立即执行一次，成功后按 intervalMs 继续；
 * 任务抛错时按指数退避（intervalMs → 2× → 4×…，上限 MAX_POLL_BACKOFF_MS），成功即复位。
 * 上一次未完成时跳过本轮，页面不可见时暂停（重新可见立即补一次），避免请求堆积与频繁重渲染。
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
    let failures = 0;
    let timer: ReturnType<typeof setTimeout> | null = null;

    const schedule = (delay: number): void => {
      if (controller.signal.aborted) return;
      if (timer !== null) clearTimeout(timer);
      timer = setTimeout(() => void tick(), delay);
    };

    const tick = async (): Promise<void> => {
      if (running || controller.signal.aborted) return;
      if (typeof document !== 'undefined' && document.visibilityState === 'hidden') {
        // 隐藏期间只保留低频检查，不发起请求；重新可见由 visibilitychange 立即触发。
        schedule(intervalMs);
        return;
      }
      running = true;
      try {
        await taskRef.current(controller.signal);
        failures = 0;
        schedule(intervalMs);
      } catch {
        if (controller.signal.aborted) return;
        failures += 1;
        schedule(Math.min(intervalMs * 2 ** failures, MAX_POLL_BACKOFF_MS));
      } finally {
        running = false;
      }
    };

    const onVisibilityChange = (): void => {
      if (document.visibilityState === 'visible') {
        if (timer !== null) clearTimeout(timer);
        timer = null;
        void tick();
      }
    };

    if (typeof document !== 'undefined') {
      document.addEventListener('visibilitychange', onVisibilityChange);
    }
    void tick();
    return () => {
      controller.abort();
      if (timer !== null) clearTimeout(timer);
      if (typeof document !== 'undefined') {
        document.removeEventListener('visibilitychange', onVisibilityChange);
      }
    };
  }, [intervalMs, key]);
}
