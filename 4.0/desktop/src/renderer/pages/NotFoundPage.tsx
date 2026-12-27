import { Link } from 'react-router-dom';
import Button from '../components/ui/Button';
import Icon from '../components/ui/Icon';

/** 未匹配路由：给出明确出口，而不是静默跳转。 */
export default function NotFoundPage() {
  return (
    <div className="flex h-full items-center justify-center">
      <div className="card w-full max-w-md p-8 text-center">
        <span className="mx-auto mb-3 flex h-11 w-11 items-center justify-center rounded-full bg-slate-100 text-slate-500">
          <Icon name="search" size={22} />
        </span>
        <h1 className="text-base font-semibold text-slate-900">没有找到这个页面</h1>
        <p className="mt-1 text-sm leading-relaxed text-slate-500">
          地址可能已变更。回到运营总览继续查看会话、告警与通道状态。
        </p>
        <div className="mt-4 flex justify-center">
          <Link to="/overview">
            <Button variant="primary" icon={<Icon name="overview" size={16} />}>
              返回运营总览
            </Button>
          </Link>
        </div>
      </div>
    </div>
  );
}
