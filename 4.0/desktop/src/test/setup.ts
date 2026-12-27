import '@testing-library/jest-dom/vitest';
import { afterEach } from 'vitest';

// 未开启 vitest globals，需手动清理 RTL 渲染结果（仅 jsdom 环境）
afterEach(async () => {
  if (typeof document !== 'undefined') {
    const { cleanup } = await import('@testing-library/react');
    cleanup();
  }
});
