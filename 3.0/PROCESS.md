# PROCESS.md — 3.0 开发进度

`3.0/` 是唯一活跃开发工作区。规则见 [`AGENTS.md`](AGENTS.md)，领域知识见 [`KNOWLEDGE.md`](KNOWLEDGE.md)，技术与 AstrBot 架构规格见 [`TECH.md`](TECH.md)。

## 1. 已实现能力

### 客服主链路与 Agent 基础
- 闲鱼消息接入（`service/xianyu/`：`mock` / `pyxianyu`）。
- 会话状态机（`service/session/`：`auto` / `paused` / `closed`，支持内存与 Redis）。
- Agent 基础组件（`service/agent/`）：`providers.py`、`llm.py`、`rules.py`（加载 `agent/reply-rules.md`）、`guard.py`（输出护栏）、`intent.py`、`ratelimit.py`、`context.py`、`chat.py`。
- 消息管线（`service/pipeline.py`）：幂等去重 → 状态校验 → 定制话术 → 生成 → 护栏 → 发送 + 审计。

### 多渠道适配与防冲突
- **核心统一抽象（`service/core/`）**：`channel.py`（`ChannelEvent`、`ChannelAttachment`、`ChannelProfile`）、`commands.py`、`dispatcher.py`、`audit.py`、`notify.py`、`reply_report.py`。
- **QQ 官方 Bot（`service/qq/`）**：WS / Webhook 接入、指令派发（`pause` / `resume` / `status` / `reply` / `note` / `copysend` / `takeover` / `help`）、群答疑与通知。
- **企业微信（`service/wecom/`）**：智能机器人 WS 长连接、群机器人 Webhook、主动推送与图片通知、回调加解密与验签。
- **个人微信（`service/wechat/` + `service/wechat_pc/`）**：
  - 网页版 Wechaty 桥接及依赖已删除退役。
  - 通知目标（`room:` / `contact:`）、发送白名单、共享接管互斥锁、入站指令路由与 `CompositeNotifier` 已实现。
  - 本机微信 4.x 适配器骨架 `service/wechat_pc/`（DB 轮询入站、UIA/OCR 出站、风控与节流模块）已落地。
- **旁路汇报**：`ReplyReporter` 默认按 `REPLY_REPORT_WINDOW_SECONDS=60` 窗口合并汇报至 QQ 群。

### 桌面端与打包（2026-12-20）
- 统一设计令牌与 `components/ui/` 基础组件；重做应用外壳、路由级 `ErrorBoundary`、404 页。
- 统一 8 个业务页面布局、表格、空态与加载态；设置页补齐个人微信自然语言指令与回复汇报窗口配置；移除已下线的 `/api/wechat/logout` 调用。
- 已完成 `service/dist/backend` 与 Windows 安装包 `desktop/release/xianyu-custom-agent-setup-0.1.0-x64.exe`（约 149.7 MB）构建。

## 2. 规划中：AstrBot 风格 Agent 驱动架构

基于现有 `core/channel.py` 与 `agent/`（已具备约 60% 骨架），分 3 阶段补齐 4 个最小模块（详细设计见 [`TECH.md`](TECH.md)）：

| 阶段 | 目标 | 关键交付 | 状态 |
|---|---|---|---|
| **阶段 1** | 后端最小闭环 | `core/` 补 `umo`、`AdapterManager`、`UnifiedPipeline`、`AgentTool` / `AgentTrace` 协议；`agent/tooling.py` 落地受控 Tool-Calling 循环（白名单 + 最大步数 + 写工具审计），已通过 `mock` 离线测试。 | 已完成 |
| **阶段 2** | 多平台收拢 | `core/channel_adapters.py` 将 `xianyu` / `qq` / `wecom` / `wechat` 挂入 `AdapterManager`，并在 `main.py` 暴露 `/api/adapters/schemas`、`/api/adapters`、`/api/adapters/{id}/toggle`、`/api/sessions/{umo}/traces`。 | 已完成 |
| **阶段 3** | 桌面端对接 | 已同步 `shared/api.ts` 与 `api/adapters.ts`，新增 Schema 驱动 `AdapterSchemaPanel`（接入设置页「通用接入」Tab）与会话内 `AgentTracePanel`（接入 `SessionDetail`），通过 `tsc`、`eslint` 与单测。 | 已完成 |

## 3. 待验证 / 遗留事项

- `service/wechat_pc/` 本机微信 4.x 真机收发、OCR/UIA 稳定性与风控策略验证。
- `pyxianyu` 真实账号字段校准（工作区当前存在相关未提交改动，待验证）。
- 桌面端安装包在真实后端与多渠道环境下的端到端回归。
- 个人微信媒体消息入站支持。
