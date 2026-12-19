# AGENTS.md — 仓库总开发规则

本文件是本仓库根目录的总开发协作规则，列出所有编码代理必须遵守的硬性约束。版本概览见 [`README.md`](README.md)，开发进度总览见 [`PROCESS.md`](PROCESS.md)，2.0 版本规则见 [`2.0/AGENTS.md`](2.0/AGENTS.md)，统一交付日志见 [`日志.md`](日志.md)。

## 开发版本约束（硬性）

- **严禁对 `1.0/` 进行任何编辑或开发。** `1.0/` 是上一版本的只读归档快照，仅用于对照历史实现或复现旧行为；不得在 `1.0/` 中新增、修改或删除任何代码、配置、测试、脚本或文档。
- **所有开发任务全部在 `2.0/` 中进行。** 新功能、缺陷修复、重构、测试、打包与专题文档更新一律以 `2.0/` 为唯一工作区；依赖安装与检查命令也须在 `2.0/service`、`2.0/desktop` 下执行。
- 若遇到确需追溯 `1.0/` 的情况，只能只读查看，不得把 `1.0/` 的 `.env`、依赖目录或构建产物复制到 `2.0/` 中混用。

## 必须遵守

### 凭据与数据

- 禁止把 Cookie、AppSecret、AppID、API Key、token、webhook URL 或个人信息写入代码、日志、审计、提交内容或仓库中的明文配置。
- 禁止修改 `.env`。桌面端密钥走 Electron `safeStorage`；后端只从环境变量读取配置。具体映射见 [`2.0/docs/configuration.md`](2.0/docs/configuration.md)。
- 不编造闲鱼商品、订单、物流、销售额等数据；数据来源和边界以 `2.0/` 代码实际能力为准。

### 架构与接口

- 适配层（`2.0/service/xianyu/`、`2.0/service/qq/`、`2.0/service/wecom/`）不得直接依赖 `2.0/service/agent/`；跨层能力走 `2.0/service/core/` 协议及依赖注入。详细依赖方向见 [`2.0/docs/architecture.md`](2.0/docs/architecture.md)。
- 桌面端与后端的运行期契约以 FastAPI `/docs` 为准；先实现并验证后端，再更新前端共享类型和调用方。不得调用或伪造未实现接口，登记表见 [`2.0/docs/api-contracts.md`](2.0/docs/api-contracts.md)。
- 闲鱼消息收发经过 `2.0/service/xianyu/`；会话处于 `paused` 时禁止自动回复；写操作须记录审计。
- 客服回复规则从 `2.0/agent/reply-rules.md` 加载并经过护栏检查，不得在代码中另行硬编码。
- 不接入个人微信或个人微信群；不使用第三方逆向 QQ 协议或个人微信逆向/外挂方案。

### 安全的桌面端实现

- Electron 渲染进程只负责 UI，不得访问文件系统、系统钥匙串、环境变量或 Node API。
- 保持 `contextIsolation: true`、`nodeIntegration: false`，preload 仅暴露有类型的显式白名单 API；配置读写 IPC 必须校验 session token。
- 凭据不能进入 Zustand、`localStorage`、`sessionStorage` 或渲染层；错误需映射为用户可读文案。
- 桌面端请求经统一 API client；后端地址不得在组件中硬编码。
- 具体进程边界、IPC、设置页、配置存储和测试约定见 [`2.0/docs/desktop-development.md`](2.0/docs/desktop-development.md)。

### 变更、验证与交付

- 修改前先检查工作区状态，阅读相关代码与下文「文档查看指引」中对应的 `2.0/` 文档，保留他人已有改动；只做满足任务所需的最小改动。
- 未经维护者确认，不得新增/删除依赖，不得修改 `2.0/agent/reply-rules.md`、闲鱼/QQ/企微适配层、会话状态机、后端路由契约、桌面端主进程/preload/IPC、构建配置、`.env.example`、`AGENTS.md`、`2.0/AGENTS.md`、`README.md`、日志历史或 `.github/` 治理/CI 配置；删除已有文件同样需要确认。
- 未经维护者明确授权，不得执行 `git commit`、`git push` 或 Issue/PR 操作；禁止强推或丢弃他人改动。
- 按改动范围在 `2.0/service` 或 `2.0/desktop` 下运行相关检查（命令见 [`2.0/README.md`](2.0/README.md) 与 [`README.md`](README.md)），并如实报告实际结果；未运行的测试不得声称通过。
- 每次交付或解决问题，统一向根目录 [`日志.md`](日志.md) 追加记录（`2.0/` 内不另建日志文件），写明日期、类型、**实际使用的模型**（人类可读名称含档位）、范围、改动、验证、遗留与提交状态；只追加，不覆盖历史。
- 提交信息遵循 Conventional Commits，正文末尾须加 `Model: <模型名>` 行（多模型协作时逐个列出）。
- 最终回复说明已完成内容、验证结果和遗留事项。

## 文档查看指引（已标定至 `2.0/`）

动手修改对应模块前，先阅读以下文档：

| 任务范围 | 必读文档 |
|---|---|
| 了解仓库结构与版本差异 | [仓库总览 README](README.md)、[2.0 README](2.0/README.md)、[2.0 AGENTS](2.0/AGENTS.md) |
| 查看已实现 / 未实现开发进度 | [全仓库进度总览 PROCESS](PROCESS.md)、[2.0 进度 PROCESS](2.0/PROCESS.md) |
| 后端模块职责、依赖方向与消息主链路 | [系统架构](2.0/docs/architecture.md) |
| Electron 进程边界、IPC、安全与前端测试 | [桌面端开发约定](2.0/docs/desktop-development.md) |
| 环境变量、敏感项存储与密钥映射 | [配置与密钥](2.0/docs/configuration.md) |
| 前后端接口登记与契约更新顺序 | [API 契约](2.0/docs/api-contracts.md) |
| 开发优先级与下一步计划 | [开发计划](2.0/docs/development-plan.md) |
| 闲鱼通道登录、探针与字段校准 | [闲鱼接入说明](2.0/docs/xianyu-setup.md) |
| 多供应商 LLM 配置、切换与排障 | [LLM 供应商说明](2.0/docs/llm-providers.md) |
| QQ 官方 Bot 接入、指令与自检 | [QQ Bot 说明](2.0/docs/qq-bot.md) |
| 每日总结、话术库与客户档案 | [学习模块说明](2.0/docs/learning.md) |
| 企业微信平台边界、后端现状与后续任务 | [企业微信技术调研](2.0/docs/wecom-integration-design.md)、[企业微信实施清单](2.0/docs/wecom-implementation-plan.md) |
| 历史交付、修复与问题排查记录 | [统一交付日志](日志.md) |
