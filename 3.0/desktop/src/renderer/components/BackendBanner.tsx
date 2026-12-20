import { useState } from 'react';
import { ipcErrorMessage } from '../api/errors';
import { getDesktopAPI } from '../api/desktop';
import { useBackendStore } from '../stores/backendStore';
import { toast } from '../stores/toastStore';
import { cn } from '../utils/format';
import Button from './ui/Button';
import Icon from './ui/Icon';

/**
 * 后端状态横幅（AGENTS.md §9 / §11.2）：未就绪时明确提示并提供「重启后端」与「查看日志」，
 * 不白屏、不静默重试。
 */
export default function BackendBanner() {
  const status = useBackendStore((state) => state.status);
  const [restarting, setRestarting] = useState(false);
  const api = getDesktopAPI();

  if (!api || !status || status.phase === 'ready') return null;

  const starting = status.phase === 'starting';

  const restart = async (): Promise<void> => {
    setRestarting(true);
    try {
      const result = await api.backend.restart();
      if (!result.ok) toast.error(ipcErrorMessage(result.code));
      else if (result.data.phase === 'ready') toast.success('本地服务已就绪');
    } finally {
      setRestarting(false);
    }
  };

  const openLog = async (): Promise<void> => {
    const result = await api.backend.openLog();
    if (!result.ok) toast.error(ipcErrorMessage(result.code));
  };

  return (
    <div
      role="status"
      className={cn(
        'flex items-center justify-between gap-4 border-b px-6 py-2 text-sm',
        starting
          ? 'border-sky-200 bg-sky-50 text-sky-900'
          : 'border-rose-200 bg-rose-50 text-rose-900',
      )}
    >
      <span className="flex min-w-0 items-center gap-2">
        <Icon name={starting ? 'clock' : 'alert'} size={15} />
        <span className="truncate">
          {starting ? status.message : `无法连接本地服务：${status.message}`}
        </span>
      </span>
      {!starting && (
        <div className="flex shrink-0 gap-2">
          <Button size="sm" variant="secondary" onClick={() => void openLog()}>
            查看日志
          </Button>
          <Button size="sm" variant="danger" loading={restarting} onClick={() => void restart()}>
            {restarting ? '重启中…' : '重启后端'}
          </Button>
        </div>
      )}
    </div>
  );
}
