import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import Badge, { StatusDot } from './Badge';
import Button from './Button';
import Card from './Card';
import EmptyState from './EmptyState';
import Icon from './Icon';
import PageHeader from './PageHeader';
import Segmented from './Segmented';

describe('UI primitives', () => {
  it('Button 在 loading 时禁用并暴露 aria-busy', () => {
    render(
      <Button variant="primary" loading>
        保存
      </Button>,
    );
    const button = screen.getByRole('button', { name: '保存' });
    expect(button).toBeDisabled();
    expect(button).toHaveAttribute('aria-busy', 'true');
  });

  it('Segmented 保持 tablist/tab 语义并回传选中值', async () => {
    const onChange = vi.fn();
    render(
      <Segmented
        value="all"
        options={[
          { value: 'all', label: '全部' },
          { value: 'paused', label: '已暂停' },
        ]}
        onChange={onChange}
        ariaLabel="状态筛选"
      />,
    );
    expect(screen.getByRole('tablist', { name: '状态筛选' })).toBeInTheDocument();
    expect(screen.getByRole('tab', { name: '全部' })).toHaveAttribute('aria-selected', 'true');
    await userEvent.click(screen.getByRole('tab', { name: '已暂停' }));
    expect(onChange).toHaveBeenCalledWith('paused');
  });

  it('Card 渲染标题、说明与操作区', () => {
    render(
      <Card title="通道状态" description="本地读取" actions={<button type="button">刷新</button>}>
        内容
      </Card>,
    );
    expect(screen.getByRole('heading', { name: '通道状态' })).toBeInTheDocument();
    expect(screen.getByText('本地读取')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '刷新' })).toBeInTheDocument();
    expect(screen.getByText('内容')).toBeInTheDocument();
  });

  it('PageHeader 输出页面标题与说明', () => {
    render(<PageHeader title="会话监控" description="每 5 秒刷新" eyebrow="日常运营" />);
    expect(screen.getByRole('heading', { name: '会话监控' })).toBeInTheDocument();
    expect(screen.getByText('每 5 秒刷新')).toBeInTheDocument();
    expect(screen.getByText('日常运营')).toBeInTheDocument();
  });

  it('EmptyState 提供空态标题与动作', () => {
    render(
      <EmptyState
        icon="chat"
        title="暂无会话"
        description="收到消息后展示"
        action={<button type="button">刷新</button>}
      />,
    );
    expect(screen.getByText('暂无会话')).toBeInTheDocument();
    expect(screen.getByText('收到消息后展示')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '刷新' })).toBeInTheDocument();
  });

  it('Badge 与 StatusDot 提供可读状态', () => {
    render(
      <>
        <Badge tone="success">已连接</Badge>
        <StatusDot tone="danger" label="通道异常" />
      </>,
    );
    expect(screen.getByText('已连接')).toHaveClass('chip-success');
    expect(screen.getByRole('img', { name: '通道异常' })).toBeInTheDocument();
  });

  it('Icon 无标题时对辅助技术隐藏', () => {
    const { container } = render(<Icon name="refresh" />);
    expect(container.querySelector('svg')).toHaveAttribute('aria-hidden', 'true');
  });
});
