# 桌面端开发约定

## 技术栈与目录

Electron 28+、React 18、TypeScript 5.x strict、Vite 5、React Router 6、Zustand、Tailwind CSS 3、Vitest 与 React Testing Library。

```text
desktop/src/
├── main/       # 窗口、安全存储、Python 子进程、IPC 路由
├── preload/    # contextBridge 显式白名单
├── renderer/   # pages、components、stores、api、hooks
└── shared/     # 主进程、preload、渲染进程共享类型
```

## 进程边界

- **主进程**管理窗口、`safeStorage`、Python 后端生命周期、IPC 路由、设置密码与短期 session token。
- **preload** 使用 `contextBridge` 暴露按用途定义、有明确类型的单个方法；不得暴露通用 `ipcRenderer.send` / `invoke`。
- **渲染进程**只负责 UI。设置 `contextIsolation: true`、`nodeIntegration: false`，保持 sandbox 开启；不得访问文件系统、钥匙串、环境变量或 Node API。
- 后端由主进程启动并通过 `/healthz` 探活。启动失败或崩溃时，界面显示可读错误和重启入口。

## IPC 与设置安全

- IPC 通道按 `domain:action` 命名；主进程验证输入类型、长度与枚举值。
- 所有 `config:*` 读写操作校验 session token。Token 只保留在内存，设置页退出或应用失焦超过 10 分钟时清除。
- 配置密码门：首次设置至少 6 位并二次确认；连续验证失败 5 次锁定 5 分钟。
- 凭据不得进入 React 持久化存储、Zustand、`localStorage` 或 `sessionStorage`。敏感字段使用 password 输入，只呈现已配置状态，留空不覆盖已保存值。
- 错误由统一映射层转换为可读提示；不得向用户展示原始堆栈或本地路径。

## UI 与 API 调用

- 跨进程/网络结构定义在 `src/shared/`，组件不得重复声明契约。
- 所有 HTTP 请求经 `renderer/api/client.ts`；组件内禁止直接 `fetch` / `axios`，后端地址由配置提供。
- 服务端状态以 API 响应为准。Zustand 仅保存 UI 状态和必要的会话列表缓存。
- 写操作提供 loading 状态和必要确认；统一使用全局 Toast，不使用 `alert`。
- 样式遵循项目现有 Tailwind 约定，不用内联 `style`。

## 配置流向

非敏感设置保存在主进程管理的 `userData/config.json`；密钥由 `safeStorage` 加密保存。启动 Python 时，主进程将配置作为环境变量注入。渲染层通过受限 preload API 访问设置，不读写配置文件。完整映射见[配置与密钥](configuration.md)。

## 开发与验证

```bash
cd desktop
pnpm install
pnpm dev
pnpm lint
pnpm tsc --noEmit
pnpm test
pnpm build
```

后端联调使用默认 `XIANYU_BACKEND=mock`，后端默认监听 `127.0.0.1:10086`。UI 改动需说明实际手动验证路径；接口契约以 `/docs` 为准，详见[API 契约](api-contracts.md)。

桌面端页面与接口对应关系以当前实现和 [API 契约](api-contracts.md) 为准。已新增「运营总览看板（`/overview`）」作为默认首页，聚合会话/回复趋势、全通道健康状态、护栏原因分布、QQ/企微双通道统计、高频问题缺口、热门商品、话术 TOP 5、告警速览及按需触发的 P3 抓取值。企业微信后端与桌面端企微配置页（设置页「企业微信 Bot 配置」Tab）均已实现，敏感凭据经 `safeStorage` 加密保存并注入后端环境变量；后续联调与清单见[企微实施清单](wecom-implementation-plan.md)。

设置页「个人微信配置」Tab 只保留发送白名单/允许会话、管理员 sender ID、全员开关与通知长度：白名单与管理员经 `safeStorage` 加密保存并注入 `WECHAT_*` 环境变量，渲染层不保存明文。页面调用 `GET /api/wechat/status` 刷新本机客户端登录/就绪、白名单数量、指令就绪与脱敏错误。网页版桥接的地址、口令、启动/停止、扫码登录与退出登录 IPC 均已删除；登录态由用户自己的微信客户端管理。

运营总览增加个人微信健康卡，四渠道（含个人微信）通道表增加“冲突拦截”列；数据来自 `GET /api/monitor/overview` 的 `channels[].conflicts`，由共享会话锁的 `<channel>.channel.conflict` 审计汇总。
