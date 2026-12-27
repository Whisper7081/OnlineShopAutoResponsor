import Badge, { StatusDot, type BadgeTone } from './ui/Badge';

const LABELS: Record<string, string> = {
  auto: '自动回复',
  paused: '已暂停',
  closed: '已关闭',
};

const TONES: Record<string, BadgeTone> = {
  auto: 'success',
  paused: 'warning',
  closed: 'neutral',
};

/** 会话状态徽标：原样展示后端返回的状态，未知取值显示原文 */
export default function StateBadge({ state }: { state: string }) {
  return (
    <Badge tone={TONES[state] ?? 'neutral'}>
      <StatusDot tone={TONES[state] ?? 'neutral'} />
      {LABELS[state] ?? state}
    </Badge>
  );
}
