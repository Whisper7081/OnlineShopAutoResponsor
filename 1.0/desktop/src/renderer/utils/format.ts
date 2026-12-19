/** 拼接条件 class，忽略假值（AGENTS.md §8：禁止字符串手拼条件 class） */
export function cn(...parts: Array<string | false | null | undefined>): string {
  return parts.filter((part): part is string => Boolean(part)).join(' ');
}

/** ISO 时间 → 本地可读时间；无法解析时原样返回 */
export function formatTime(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString('zh-CN', { hour12: false });
}
