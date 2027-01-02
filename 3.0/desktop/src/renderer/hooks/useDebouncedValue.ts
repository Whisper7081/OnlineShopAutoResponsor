import { useEffect, useState } from 'react';

/** 输入防抖：`delayMs` 内没有新值时才更新，避免每次按键都触发后端查询。 */
export function useDebouncedValue<T>(value: T, delayMs: number): T {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => setDebounced(value), delayMs);
    return () => clearTimeout(timer);
  }, [value, delayMs]);
  return debounced;
}
