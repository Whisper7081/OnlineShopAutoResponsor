import { cn } from '../../utils/format';

export interface SegmentedOption<T extends string> {
  value: T;
  label: string;
}

interface SegmentedProps<T extends string> {
  value: T;
  options: ReadonlyArray<SegmentedOption<T>>;
  onChange(value: T): void;
  ariaLabel: string;
  className?: string;
}

/**
 * 分段控件：用于状态筛选与时间窗口。
 * 使用 tablist/tab 语义，保留原有键盘与测试选择器行为。
 */
export default function Segmented<T extends string>({
  value,
  options,
  onChange,
  ariaLabel,
  className,
}: SegmentedProps<T>) {
  return (
    <div role="tablist" aria-label={ariaLabel} className={cn('segmented', className)}>
      {options.map((option) => (
        <button
          key={option.value}
          type="button"
          role="tab"
          aria-selected={value === option.value}
          className="segmented-item"
          onClick={() => onChange(option.value)}
        >
          {option.label}
        </button>
      ))}
    </div>
  );
}
