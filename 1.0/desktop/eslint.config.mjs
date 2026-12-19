import js from '@eslint/js';
import reactHooks from 'eslint-plugin-react-hooks';
import globals from 'globals';
import tseslint from 'typescript-eslint';

// 渲染进程禁止导入 Node 内置模块与 electron（AGENTS.md §7.3 / §11.9）
const nodeBuiltins = [
  'fs', 'path', 'child_process', 'os', 'crypto', 'net', 'http', 'https', 'url', 'util',
  'stream', 'process', 'buffer', 'events', 'worker_threads', 'electron',
];

export default tseslint.config(
  { ignores: ['out/**', 'dist/**', 'release/**', 'node_modules/**', 'postcss.config.cjs'] },
  js.configs.recommended,
  ...tseslint.configs.recommended,
  {
    files: ['**/*.{ts,tsx}'],
    rules: {
      '@typescript-eslint/no-explicit-any': 'error',
      '@typescript-eslint/no-unused-vars': ['error', { argsIgnorePattern: '^_' }],
    },
  },
  {
    files: ['src/main/**/*.ts', 'src/preload/**/*.ts', '*.config.{ts,mjs}', 'electron.vite.config.ts'],
    languageOptions: { globals: globals.node },
  },
  {
    files: ['src/renderer/**/*.{ts,tsx}'],
    languageOptions: { globals: globals.browser },
    plugins: { 'react-hooks': reactHooks },
    rules: {
      ...reactHooks.configs.recommended.rules,
      'no-restricted-imports': [
        'error',
        {
          paths: nodeBuiltins.map((name) => ({ name, message: '渲染进程禁止使用 Node/Electron 模块' })),
          patterns: [{ group: ['node:*'], message: '渲染进程禁止使用 Node 内置模块' }],
        },
      ],
      'no-restricted-syntax': [
        'error',
        {
          selector: "JSXAttribute[name.name='style']",
          message: '禁止内联 style，请使用 Tailwind class（AGENTS.md §5.2）',
        },
        {
          selector: "CallExpression[callee.name='fetch']",
          message: '请求必须经 src/renderer/api/client.ts（AGENTS.md §5.2）',
        },
        {
          selector: "CallExpression[callee.name='alert']",
          message: '禁止 alert，统一走 Toast（AGENTS.md §11.7）',
        },
      ],
    },
  },
  {
    // client.ts 是唯一允许调用 fetch 的位置
    files: ['src/renderer/api/client.ts'],
    rules: { 'no-restricted-syntax': 'off' },
  },
);
