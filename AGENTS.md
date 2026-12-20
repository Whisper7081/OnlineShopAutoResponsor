# AGENTS.md — 仓库总开发规则

本文件是本仓库根目录的总开发协作规则。版本概览见 [`README.md`](README.md)，开发进度总览见 [`PROCESS.md`](PROCESS.md)，3.0 版本规则见 [`3.0/AGENTS.md`](3.0/AGENTS.md)，统一交付日志见 [`日志.md`](日志.md)。

## 开发版本约束（硬性）

- **严禁对 `1.0/` 和 `2.0/` 进行编辑或开发。** 两者均作为只读对照快照保留。
- **所有新开发任务全部在 `3.0/` 中进行。** `3.0/` 是从 `2.0/` 非 Markdown 文件建立的独立开发工作区。
- 只允许只读查看 `1.0/`、`2.0/`；不得把它们的 `.env`、依赖目录或构建产物混用到 `3.0/`。

## 必须遵守

### 凭据与数据

- 禁止把 Cookie、AppSecret、AppID、API Key、token、webhook URL 或个人信息写入代码、日志、审计、提交内容或明文配置。
- 禁止修改 `.env`。桌面端密钥走 Electron `safeStorage`；后端只从环境变量读取配置。
- 不编造商品、订单、物流、销售额等数据；数据来源和边界以 `3.0/` 代码实际能力为准。

### 架构与接口

- 适配层（`3.0/service/xianyu/`、`3.0/service/qq/`、`3.0/service/wecom/`、`3.0/service/wechat/`）不得直接依赖 `3.0/service/agent/`；跨层能力走 `3.0/service/core/` 协议及依赖注入。
- 桌面端与后端的运行期契约以 FastAPI `/docs` 为准；先实现并验证后端，再更新前端共享类型和调用方，不得调用或伪造未实现接口。
- 闲鱼消息收发经过 `3.0/service/xianyu/`；会话处于 `paused` 时禁止自动回复；写操作须记录审计。
- 客服回复规则从 `3.0/agent/reply-rules.md` 加载并经过护栏检查。
- 允许并推进个人微信号与个人微信群接入；个人微信桥接、协议或客户端实现必须隔离在 `3.0/service/wechat/` 或独立桥接进程，不得直接依赖 `3.0/service/agent/`。账号登录态、二维码与凭据仍不得写入代码、日志、审计或提交内容；联系人标识可按审计需要记录。

### 安全的桌面端实现

- Electron 渲染进程只负责 UI，不得访问文件系统、系统钥匙串、环境变量或 Node API。
- 保持 `contextIsolation: true`、`nodeIntegration: false`，preload 仅暴露有类型的显式白名单 API。
- 凭据不能进入 Zustand、`localStorage`、`sessionStorage` 或渲染层。
- 桌面端请求经统一 API client；后端地址不得在组件中硬编码。

### 变更、验证与交付

- 修改前先检查工作区状态并阅读 `3.0/` 文档，保留他人已有改动；只做满足任务所需的最小改动。
- 未经维护者明确授权，不得新增/删除依赖，不得修改构建配置、`.env.example`、根规则或执行 git commit、push、Issue/PR 操作。
- 按改动范围在 `3.0/service` 或 `3.0/desktop` 下运行相关检查，并如实报告实际结果。
- 每次交付向根目录 [`日志.md`](日志.md) 追加记录，写明日期、类型、实际使用模型、范围、改动、验证、遗留与提交状态。

## 文档查看指引

| 任务范围 | 必读文档 |
|---|---|
| 了解仓库结构与版本差异 | [仓库总览 README](README.md)、[3.0 README](3.0/README.md)、[3.0 AGENTS](3.0/AGENTS.md) |
| 查看开发进度与步骤 | [PROCESS](PROCESS.md)、[3.0 PROCESS](3.0/PROCESS.md)、[3.0 STEP](3.0/STEP.MD) |
| 后端模块职责与消息主链路 | [3.0 架构](3.0/docs/architecture.md) |
| 桌面端进程边界与安全 | [3.0 桌面端约定](3.0/docs/desktop-development.md) |
| 环境变量与密钥 | [3.0 配置](3.0/docs/configuration.md) |
| API 契约 | [3.0 API 契约](3.0/docs/api-contracts.md) |
| 微信/企微能力边界 | [3.0 企微调研](3.0/docs/wecom-integration-design.md) |
| 交付记录 | [统一交付日志](日志.md) |
