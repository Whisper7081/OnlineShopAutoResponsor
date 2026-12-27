import { resolve } from 'node:path';
import react from '@vitejs/plugin-react';
import { defineConfig, externalizeDepsPlugin } from 'electron-vite';

// 开发态后端地址：只在 Vite 代理里使用，渲染进程一律走相对路径（不硬编码后端地址）。
// 生产态由主进程的 app:// 协议把 /api 与 /healthz 转发到后端（见 src/main/protocol.ts）。
const backendPort = Number(process.env.BACKEND_PORT ?? '10086');
const backendTarget = `http://127.0.0.1:${backendPort}`;

export default defineConfig({
  main: {
    plugins: [externalizeDepsPlugin()],
    build: {
      rollupOptions: { input: { index: resolve(__dirname, 'src/main/index.ts') } },
    },
  },
  preload: {
    plugins: [externalizeDepsPlugin()],
    build: {
      rollupOptions: { input: { index: resolve(__dirname, 'src/preload/index.ts') } },
    },
  },
  renderer: {
    root: resolve(__dirname, 'src/renderer'),
    plugins: [react()],
    server: {
      proxy: {
        '/api': { target: backendTarget, changeOrigin: true },
        '/healthz': { target: backendTarget, changeOrigin: true },
      },
    },
    build: {
      rollupOptions: { input: { index: resolve(__dirname, 'src/renderer/index.html') } },
    },
  },
});
