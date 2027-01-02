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
- 所有 `config:*` 读写操作校验 session token。Token 只保留在主进程内存与渲染层 React state；验证通过后本次应用运行期间持续有效，切换页面、进入设置页或窗口失焦不会再次要求验证，只有点击“立即锁定”或应用退出才失效。
- 应用级密码门：打开软件即验证身份；首次设置至少 6 位并二次确认，同时必须自行填写找回密码的问题与答案（答案仅存哈希）。连续验证失败 3 次后锁定，锁定时间依次为 5、10、15 分钟（第 4 次及以后保持 15 分钟），锁定状态与已触发次数写入 `safeStorage`，重启应用不会绕过。
- 受信任设备：验证时可勾选“在此受信任设备上记住登录”，标记仅保存在本机安全存储；下次打开应用由主进程自动登录。可在「系统设置 → 安全」手动关闭；修改密码、找回密码后自动清除。
- 忘记密码：通过预设的找回问题与答案验证后重置密码；错误答案同样计入 3 次机会并触发锁定阶梯。未设置找回问题时只能先登录后在「系统设置 → 安全」中补设。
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

### 通用接入 Schema 字段交互

「通用接入」面板读取后端 `/api/adapters/schemas` 的字段元数据：

- `select` 字段渲染为按钮，点击展开模式快捷列表（如闲鱼后端 `mock` / `pyxianyu`），点选即保存；
- `string` 字段渲染为按钮，点击展开输入区，填写后直接保存；非密钥字段回显当前值，密钥字段只显示“已配置/未设置”；
- 保存经受限 IPC `config:set-adapter-field` 校验 session token 与字段白名单：普通字段写入 `ConfigStore`，密钥字段写入加密 `secrets.bin`，闲鱼 Cookie 字段仅提示前往登录态管理扫码，不接受渲染进程提交凭据；未登记或非 `string` / `select` 类型的字段保持只读；
- 保存配置字段后需重启后端生效，面板提供“重启后端”入口。重新读取配置后宿主设置页会同步最新快照，避免旧状态覆盖刚保存的值。

### 自动获取供应商模型

- 「系统设置 → LLM 配置 → 多供应商」中每张供应商卡片的模型字段旁提供“获取模型”按钮；点击经受限 IPC `config:fetch-provider-models`（校验 session token）由主进程请求 `GET {base_url}/models`。
- 主进程优先使用该卡片当前输入的草稿 API Key；草稿为空时读取 `safeStorage` 中对应 `api_key_env` 的密钥（缺失时回退单供应商 `LLM_API_KEY`）。密钥只在主进程内存与请求头中使用，结果只向渲染层返回模型名，不回显密钥、不写日志或明文配置。
- 只允许 `http://` / `https://` 地址，拒绝 URL 内嵌账号密码，禁止自动跟随重定向，并限制请求超时与响应大小；`/models` 不支持（404）或鉴权失败时返回可读提示，用户仍可手动填写模型名。
- 获取结果在模型字段下方以下拉列表展示，选择模型会回填 `model` 字段；保存配置并重启后端后才生效。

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

## 界面体系（3.0 统一视觉）

桌面端 3.0 的界面在原有页面上做了统一整理，目标是“本地运营台”而不是后台模板：

- **设计令牌**：`tailwind.config.ts` 增加 `canvas`（页面底色）、`brand`（闲鱼黄强调色）、`ink`、`shadow-card` / `shadow-lift` 与中文字体栈；`src/renderer/index.css` 用 `@layer components` 定义 `.card`、`.btn-*`、`.input`、`.chip-*`、`.data-table`、`.segmented`、`.empty-state`、`.skeleton`、`.nav-item` 等语义类，页面不再各自拼装边框与间距。
- **基础组件**：`src/renderer/components/ui/` 提供 `Button`、`Card`、`PageHeader`、`Badge` / `StatusDot`、`EmptyState`、`Skeleton` / `TableSkeleton`、`Segmented` 与内联 SVG `Icon`（不新增图标依赖、不使用 emoji 充当图标）。
- **应用外壳**：`Layout` 改为左侧图标导航 + 顶部状态入口；提供“跳到主要内容”链接、`aria-current` 当前页、窗口标题随路由切换；后端异常仍由 `BackendBanner` 提示并保留“查看日志 / 重启后端”。
- **错误与空态**：每个路由包在 `ErrorBoundary` 内，单页渲染异常不再白屏；未匹配路由显示可返回的 404 页面；列表加载使用骨架屏，空数据用 `EmptyState` 说明原因与下一步。
- **页面约定**：页面统一使用 `PageHeader` + `Card` 组合；表格使用 `.data-table`（吸顶表头、行悬停、选中态），写操作仍走 `ConfirmDialog` 二次确认并保留 loading 文案；所有文案与角色语义保持与既有测试一致。
- **设置页**：配置分组改为可横向滚动的图标 Tab；新增“个人微信自然语言指令”开关与确认有效期、“跨渠道回复汇报聚合窗口”字段，分别映射 `WECHAT_NL_ENABLED`、`WECHAT_NL_CONFIRM_TTL_SECONDS`、`REPLY_REPORT_WINDOW_SECONDS`。敏感字段仍只显示“已配置/未配置”，不进入渲染层状态。
- **校验**：`pnpm tsc --noEmit`、`pnpm lint`、`pnpm test`、`pnpm build`；本次同时用静态预览 + 模拟接口检查 1280×800 下侧栏、表格与卡片布局，未启动真实后端与微信客户端。

## 打包 Windows 安装包

先重建 Python 后端，否则安装包里的 `backend.exe` 仍是旧版本：

```powershell
cd service
./scripts/build_backend.ps1   # 产物：service/dist/backend/{backend.exe,_internal}
```

再打 Electron 安装包：

```powershell
cd desktop
pnpm package:win              # 产物：desktop/release/xianyu-custom-agent-setup-<version>-x64.exe
```

安装包内置 `resources/backend/` 与 `resources/agent/reply-rules.md`；首次启动由主进程把规则复制到 `userData/agent/`，安装目录只读也能运行。

> **路径限制**：electron-builder 生成 NSIS 卸载器时会执行安装包临时文件。若工程路径含中文（本仓库的 `网店` 目录即如此），卸载器生成会以 exit code 2 失败。解决方式是把输出目录指向纯 ASCII 路径，构建完再把安装包拷回 `release/`：
>
> ```powershell
> npx electron-builder --config electron-builder.yml --win nsis `
>   -c.directories.output="C:\Temp\xianyu-release"
> Copy-Item "C:\Temp\xianyu-release\xianyu-custom-agent-setup-*-x64.exe" release\
> ```

当前 `win.signAndEditExecutable: false`，安装包与主程序未签名、未写入自定义图标；如需正式分发需配置代码签名证书后再开启。

## 扫码登录凭据获取

独立临时窗口由主进程读取网页端与 API 域 Cookie，按根域优先合并后提交既有 /api/xianyu/login。校验请求禁止重定向，限制为 25 秒；网络或 HTTP 失败允许重新尝试，窗口关闭后忽略迟到结果。成功结果仅按白名单返回脱敏账号、重连状态与时间。桌面端不再提供手动粘贴入口，通用接入字段白名单也拒绝 XIANYU_COOKIE。

## 商品与历史信息同步

扫码后可在登录页明确切换到真实通道并重启后端。真实模式启动/重新登录自动同步在售商品，WebSocket 就绪后回填最近会话。登录页轮询并展示两类进度、部分成功和独立重试；商品看板提供一键同步并保留未保存草稿，会话监控提供只读同步。默认 memory 会话在重启时清空，切换操作旁展示该提示。前端使用已实现的 /api/items/sync-all 与 /api/xianyu/sync-conversations，等待时间 125 秒。
