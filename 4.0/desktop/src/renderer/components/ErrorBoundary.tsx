import { Component, type ErrorInfo, type ReactNode } from 'react';
import Button from './ui/Button';

interface ErrorBoundaryProps {
  children: ReactNode;
}

interface ErrorBoundaryState {
  hasError: boolean;
}

/**
 * 渲染层错误兜底：单个页面组件抛错时不整窗白屏，保留可读提示与恢复入口。
 * 不向用户展示堆栈与本地路径（AGENTS.md §11.7）。
 */
export default class ErrorBoundary extends Component<ErrorBoundaryProps, ErrorBoundaryState> {
  override state: ErrorBoundaryState = { hasError: false };

  static getDerivedStateFromError(): ErrorBoundaryState {
    return { hasError: true };
  }

  override componentDidCatch(error: Error, info: ErrorInfo): void {
    console.error('[renderer] 页面渲染失败', error, info.componentStack);
  }

  override render(): ReactNode {
    if (!this.state.hasError) return this.props.children;

    return (
      <div className="flex h-full items-center justify-center p-8">
        <div className="card w-full max-w-md p-6 text-center">
          <div className="mx-auto mb-3 flex h-11 w-11 items-center justify-center rounded-full bg-rose-50 text-rose-600">
            <svg
              viewBox="0 0 24 24"
              width="22"
              height="22"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.7"
              strokeLinecap="round"
              strokeLinejoin="round"
              aria-hidden="true"
            >
              <path d="M12 4 21 20H3z" />
              <path d="M12 10v4" />
              <path d="M12 17.2h.01" />
            </svg>
          </div>
          <h1 className="text-base font-semibold text-slate-900">页面加载出错</h1>
          <p className="mt-1 text-sm leading-relaxed text-slate-500">
            该页面的界面渲染出现异常，其他功能不受影响。可以重新加载界面恢复。
          </p>
          <div className="mt-4 flex justify-center gap-2">
            <Button variant="secondary" onClick={() => window.location.reload()}>
              重新加载界面
            </Button>
            <Button variant="primary" onClick={() => this.setState({ hasError: false })}>
              返回并重试
            </Button>
          </div>
        </div>
      </div>
    );
  }
}
