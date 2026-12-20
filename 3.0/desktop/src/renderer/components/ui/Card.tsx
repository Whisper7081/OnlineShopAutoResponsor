import type { ReactNode } from 'react';
import { cn } from '../../utils/format';

interface CardProps {
  title?: ReactNode;
  description?: ReactNode;
  actions?: ReactNode;
  children?: ReactNode;
  className?: string;
  bodyClassName?: string;
  /** 无内容区边距时传 false，例如整块表格 */
  padded?: boolean;
  id?: string;
}

/** 统一卡片：标题 / 说明 / 操作区 + 内容区，避免各页面重复拼装边框与间距。 */
export default function Card({
  title,
  description,
  actions,
  children,
  className,
  bodyClassName,
  padded = true,
  id,
}: CardProps) {
  const hasHeader = Boolean(title || description || actions);
  return (
    <section id={id} className={cn('card', className)}>
      {hasHeader && (
        <div className="card-header">
          <div className="min-w-0">
            {title && <h2 className="card-title">{title}</h2>}
            {description && <p className="card-desc">{description}</p>}
          </div>
          {actions && <div className="flex shrink-0 flex-wrap items-center gap-2">{actions}</div>}
        </div>
      )}
      {padded ? <div className={cn('card-body', bodyClassName)}>{children}</div> : children}
    </section>
  );
}
