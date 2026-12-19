import { useEffect } from 'react';
import { getDesktopAPI } from '../api/desktop';
import { useBackendStore } from '../stores/backendStore';

/** 订阅主进程推送的后端状态；挂载时主动拉取一次 */
export function useBackendStatus(): void {
  const setStatus = useBackendStore((state) => state.setStatus);

  useEffect(() => {
    const api = getDesktopAPI();
    if (!api) return;
    let active = true;
    void api.backend.getStatus().then((result) => {
      if (active && result.ok) setStatus(result.data);
    });
    const unsubscribe = api.backend.onStatusChange((status) => setStatus(status));
    return () => {
      active = false;
      unsubscribe();
    };
  }, [setStatus]);
}
