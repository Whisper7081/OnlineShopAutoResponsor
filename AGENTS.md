# AGENTS.md — 仓库总开发规则

本文件是仓库根目录的总协作规则。版本概览见 [`README.md`](README.md)，进度总览见 [`PROCESS.md`](PROCESS.md)，`3.0` 规则见 [`3.0/AGENTS.md`](3.0/AGENTS.md)，统一交付日志见 [`日志.md`](日志.md)。

## 开发版本约束（硬性）

- **严禁编辑或开发 `1.0/` 与 `2.0/`。** 两者仅作只读快照保留。
- **所有新开发任务全部在 `3.0/` 中进行。** 不得把旧版本的 `.env`、依赖目录或构建产物混入 `3.0/`。

## 必须遵守

### 1. 凭据与数据安全

- 禁止将 Cookie、AppSecret、AppID、API Key、token、webhook URL、二维码或个人信息写入代码、日志、审计、提交内容或明文配置。
- 禁止修改 `.env`。桌面端敏感配置走 Electron `safeStorage`；后端只从环境变量读取配置。
- 不编造商品、订单、物流、销售额等数据；能力边界以 `3.0/` 实际代码为准。

### 2. 分层架构与接口契约

- 适配层（`3.0/service/xianyu/`、`3.0/service/qq/`、`3.0/service/wecom/`、`3.0/service/wechat/`、`3.0/service/wechat_pc/`）**严禁直接依赖 `3.0/service/agent/`**；跨层能力一律经 `3.0/service/core/` 协议及依赖注入衔接。
- 桌面端与后端运行期契约以 FastAPI `/docs` 为准；先实现并验证后端，再更新前端共享类型和调用方，不得调用或伪造未实现接口。
- 闲鱼消息收发经过 `3.0/service/xianyu/`；会话处于 `paused` 时**绝不自动回复**；所有写操作必须记录审计。
- 客服回复规则以 `3.0/agent/reply-rules.md` 为底座，所有对外输出必须经过 `3.0/service/agent/guard.py` 护栏检查。
- 个人微信方向已切换为本机微信 4.x 客户端（`3.0/service/wechat_pc/` + `3.0/service/wechat/`），同样受适配层隔离与凭据安全约束；登录态、二维码与聊天隐私不得写入仓库、日志或审计。

### 3. AstrBot 架构演进约束

- 新架构改造严格按 `3.0/TECH.md` 分阶段落地（后端最小闭环 → 多平台收拢 → 桌面端对接），禁止一把梭推翻现有主链路。
- 受控 Tool-Calling Agent 必须使用白名单工具和最大步数上限（防死循环与 token 失控）；写入/协作工具必须写审计，超步数/异常强制转人工兜底。

### 4. 安全的桌面端实现

- Electron 渲染进程仅负责 UI，不得访问文件系统、系统钥匙串、环境变量或 Node API。
- 保持 `contextIsolation: true`、`nodeIntegration: false`，preload 仅暴露有类型的显式白名单 API。
- 凭据不得进入 Zustand、`localStorage`、`sessionStorage` 或渲染层；请求经统一 API client，后端地址不得在组件内硬编码。

### 5. 变更、验证与交付

- 修改前先检查 `git status` 与相关文档，保留他人已有改动；只做满足任务所需的最小改动。
- 未经维护者明确授权，不得新增/删除依赖，不得修改构建配置、`.env.example`、根规则，或执行 `git commit`、`push`、Issue/PR 操作。
- 按改动范围在 `3.0/service` 或 `3.0/desktop` 下运行对应检查并如实报告结果。
- 每次交付向根目录 [`日志.md`](日志.md) 追加记录（日期、类型、实际使用模型、范围、改动、验证、遗留、提交状态）。

## 文档查看指引

| 任务范围 | 必读文档 |
|---|---|
| 仓库结构与版本差异 | [README.md](README.md)、[3.0/README.md](3.0/README.md)、[3.0/AGENTS.md](3.0/AGENTS.md) |
| 开发进度与路线图 | [PROCESS.md](PROCESS.md)、[3.0/PROCESS.md](3.0/PROCESS.md)、[3.0/STEP.MD](3.0/STEP.MD) |
| 领域知识、规则与术语 | [3.0/KNOWLEDGE.md](3.0/KNOWLEDGE.md) |
| 技术架构与 AstrBot 规格 | [3.0/TECH.md](3.0/TECH.md)、[3.0/docs/architecture.md](3.0/docs/architecture.md) |
| 桌面端安全与配置 | [3.0/docs/desktop-development.md](3.0/docs/desktop-development.md)、[3.0/docs/configuration.md](3.0/docs/configuration.md) |
| API 契约 | [3.0/docs/api-contracts.md](3.0/docs/api-contracts.md) |
| 个人微信与企业微信边界 | [3.0/docs/wechat-pc-integration-design.md](3.0/docs/wechat-pc-integration-design.md)、[3.0/docs/wecom-integration-design.md](3.0/docs/wecom-integration-design.md) |
| 统一交付日志 | [日志.md](日志.md) |
