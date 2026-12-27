import { cn } from '../../utils/format';

interface SkeletonProps {
  className?: string;
}

/** 骨架屏占位：只在首屏加载时使用，避免页面在“加载中”与内容之间跳动。 */
export default function Skeleton({ className }: SkeletonProps) {
  return <div aria-hidden="true" className={cn('skeleton h-4 w-full', className)} />;
}

/** 表格骨架：按列数铺满，加载完成后由真实表格替换。 */
export function TableSkeleton({ rows = 5, columns = 4 }: { rows?: number; columns?: number }) {
  return (
    <div className="space-y-2.5 p-4" aria-hidden="true">
      {Array.from({ length: rows }, (_, rowIndex) => (
        <div key={rowIndex} className="flex gap-3">
          {Array.from({ length: columns }, (_, columnIndex) => (
            <Skeleton
              key={columnIndex}
              className={cn('h-5', columnIndex === 0 ? 'w-1/4' : 'flex-1')}
            />
          ))}
        </div>
      ))}
    </div>
  );
}
