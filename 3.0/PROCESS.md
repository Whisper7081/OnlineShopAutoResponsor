# PROCESS.md — 3.0 开发进度

3.0 是当前唯一开发版本，工作区来自 `2.0/` 的非 Markdown 内容复制。`1.0/` 与 `2.0/` 为只读快照。总开发步骤见 [`STEP.MD`](STEP.MD)，协作规则见 [`AGENTS.md`](AGENTS.md)。

## 已继承能力

- 闲鱼消息自动回复、回复护栏、人工暂停/恢复与会话状态机。
- QQ 官方 Bot、企业微信后端、共享多渠道防冲突、学习与监控模块的非 Markdown 源码。
- Electron 桌面端及现有配置、状态和资料页面的非 Markdown 源码。

## 桌面端界面与打包（2026-12-20）

- 建立统一设计令牌（`canvas` / `brand` / `ink`、卡片阴影、中文字体栈）与 `components/ui/` 基础组件（Button、Card、PageHeader、Badge、EmptyState、Skeleton、Segmented、Icon）。
- 重做应用外壳：图标侧栏、当前页高亮、服务状态入口、跳到主要内容、按路由更新窗口标题；新增路由级 `ErrorBoundary` 与 404 页。
- 统一 8 个页面的标题、卡片、表格、空态与加载态；会话页改为列表 + 详情双栏，告警/审计/档案页改用吸顶表头表格。
- 设置页补齐个人微信自然语言指令（`WECHAT_NL_ENABLED` / `WECHAT_NL_CONFIRM_TTL_SECONDS`）与回复汇报聚合窗口（`REPLY_REPORT_WINDOW_SECONDS`）；删除已下线的 `/api/wechat/logout` 调用。
- 已重建 `service/dist/backend` 并输出安装包 `desktop/release/xianyu-custom-agent-setup-0.1.0-x64.exe`（约 149.7 MB）。真实后端、微信登录与收发未在本轮联调（维护者要求不连接微信）。

## 微信发送板块

### 当前状态

- 已实现个人微信号 / 个人微信群捞人通知：后端 `service/wechat_pc/` 直接驱动本机微信 4.x 客户端（读取本地库、UI 发送），支持个人群（`room:`）和个人联系人（`contact:`）目标；网页版桥接已删除。
- 已实现个人微信群/联系人入站文本转发到 `POST /api/wechat/events`，按 `WECHAT_NOTIFY_TARGETS` 会话白名单和 `WECHAT_ADMIN_USER_IDS`/`WECHAT_ALLOW_ALL_MEMBERS` 授权后交给共享 `CommandDispatcher`（`WECHAT_PROFILE`）；支持 `pause` / `resume` / `status` / `reply` / `note` / `copysend` / `help`，桥接把回复发回原会话。
- 已实现 `GET /api/wechat/status`、`/healthz.wechat_configured`、目标解析、桥接重试/幂等请求 ID、通知审计与离线测试；捞人 / 定制订单 / 告警三类通知可经 `CompositeNotifier` 发送。
- 已完成桌面端「个人微信配置」页：桥接地址、超时、重试与通知长度写入普通配置；桥接口令、通知目标与会话白名单、管理员 sender ID 仅经 Electron `safeStorage` 加密保存并注入 `WECHAT_*` 环境变量。页面可刷新桥接登录/就绪状态，并通过设置会话 token 校验的受限 IPC 在系统浏览器打开本机 loopback 扫码页，二维码与口令不经过渲染进程。
- 已新增 `service/scripts/wechat_check.py`：可等待扫码登录就绪，并在就绪后向全部已配置目标发送一条自检消息；只输出数量与结果，不输出联系人标识，发送结果写入既有审计日志。
- 已加固发送白名单：桥接客户端在发送 HTTP 前按 `WECHAT_NOTIFY_TARGETS` 再校验一次，名单外目标返回 `target_not_allowed` 且不发起请求；个人微信入站仍只接受白名单会话。桌面端文案统一为“发送白名单 / 允许的会话”。
- 已修复多渠道防冲突：共享 `CommandDispatcher` 现在识别 QQ、企业微信和个人微信三种接管渠道；个人微信接管后其他渠道的 `reply` / `note` / `copysend` / `pause` 被阻止并写 `<渠道>.channel.conflict`，`takeover` 可切换、`resume` 可释放。运营总览增加个人微信健康卡、三通道行及冲突拦截次数。
- 桌面端新增个人微信桥接控制：受限 IPC 启动/停止由桌面托管的独立桥接进程（Electron 自带 Node、登录态放 userData、环境变量传口令），桥接新增需 Bearer 口令的 `POST /logout` 与后端 `POST /api/wechat/logout`，页面有「启动桥接」「停止桥接」「打开扫码登录页」「退出登录」按钮及二次确认。
- 已完成开发基线复制、个人微信桥接协议与文档；图片/文件/语音入站与真实账号扫码测试群联调尚未完成。

### 可借鉴技术

- Wechaty 消息事件入口、扫码回调、登录/退出生命周期和群聊 @ 过滤。
- 私聊/群聊唤醒关键词、按联系人隔离上下文、reset 关键词清理上下文。
- 发送前统一处理超时、重试和错误反馈。

### 明确边界

- 个人微信登录态与二维码由独立桥接进程管理，不写入代码、日志、审计或仓库；联系人标识可按审计需要记录；后端仅经本机 HTTP 调用桥接。
- 当前采用 Wechaty 社区个人微信协议，平台升级可能导致登录或收发失效；需真实账号和测试群验证后再扩大使用。
- 新接口先实现并验证后端，再更新桌面端调用方；敏感凭据不得进入明文文件、日志或前端状态。

## 下一步

个人微信接入改道：网页版协议（Wechaty + `wechaty-puppet-wechat4u`）退役，改为接本机微信 4.x 客户端
（读取=本地库解密，发送=UIA/坐标+OCR，不做 DLL 注入），设计与选型见
[`docs/wechat-pc-integration-design.md`](docs/wechat-pc-integration-design.md)。按该文档 P1–P5 推进：
`service/wechat_pc/` 适配器骨架与 `WECHAT_TRANSPORT=pc` 开关已完成（P1）；下一步 P2 只读接入需先由维护者确认
`wechatauto-replica` 依赖与封号风险，再做真机验证，最后改桌面端并删除 Node 桥接。每个阶段完成后更新本文件和根目录
[`../日志.md`](../日志.md)。
