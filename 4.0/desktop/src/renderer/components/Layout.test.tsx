import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { beforeEach, describe, expect, it } from 'vitest';
import { useBackendStore } from '../stores/backendStore';
import Layout from './Layout';

function renderLayout(initial = '/sessions') {
  return render(
    <MemoryRouter initialEntries={[initial]}>
      <Routes>
        <Route element={<Layout />}>
          <Route path="/overview" element={<div>总览内容</div>} />
          <Route path="/agent" element={<div>工作台内容</div>} />
          <Route path="/sessions" element={<div>会话内容</div>} />
          <Route path="/settings" element={<div>设置内容</div>} />
        </Route>
      </Routes>
    </MemoryRouter>,
  );
}

describe('Layout', () => {
  beforeEach(() => {
    useBackendStore.setState({ status: null });
  });

  it('渲染主导航、跳过链接与当前页标题', () => {
    renderLayout('/sessions');
    expect(screen.getByRole('navigation', { name: '主导航' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '跳到主要内容' })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: '会话监控' })).toHaveAttribute('aria-current', 'page');
    expect(screen.getByText('会话内容')).toBeInTheDocument();
    expect(document.title).toBe('会话监控 · 闲鱼客服助手');
  });

  it('服务未就绪时在侧栏展示可点击的状态入口', async () => {
    renderLayout('/overview');
    const entry = screen.getByRole('link', { name: '查看本地服务状态与系统设置' });
    expect(entry).toHaveTextContent('桌面模式未连接');
    await userEvent.click(entry);
    expect(screen.getByText('设置内容')).toBeInTheDocument();
  });

  it('提供独立的 Agent 工作台导航入口并更新页面标题', () => {
    renderLayout('/agent');
    expect(screen.getByRole('link', { name: 'Agent 工作台' })).toHaveAttribute(
      'aria-current',
      'page',
    );
    expect(screen.getByText('工作台内容')).toBeInTheDocument();
    expect(document.title).toBe('Agent 工作台 · 闲鱼客服助手');
  });
});
