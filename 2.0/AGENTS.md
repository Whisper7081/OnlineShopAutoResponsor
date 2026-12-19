# AGENTS.md — 仓库协作规则

本文件列出所有编码代理必须遵守的项目规则。专题说明见 [`docs/architecture.md`](docs/architecture.md)、[`docs/desktop-development.md`](docs/desktop-development.md)、[`docs/configuration.md`](docs/configuration.md)、[`docs/api-contracts.md`](docs/api-contracts.md)。

## 项目概览

- Electron + React/TypeScript 桌面端，Python 3.11+ / FastAPI 后端；闲鱼消息通道由 `service/xianyu/` 管理，QQ 官方 Bot 已实现。
- 企业微信 2.0 后端已接入官方智能机器人长连接、群机器人 webhook 与 URL 回调模式，桌面端已提供「企业微信 Bot 配置」Tab（密钥经 `safeStorage` 加密），见 [`docs/wecom-integration-design.md`](docs/wecom-integration-design.md) 与 [`docs/wecom-implementation-plan.md`](docs/wecom-implementation-plan.md)。不接入个人微信或个人微信群，不使用逆向/外挂方案。
- 项目层次和依赖边界见 [`docs/architecture.md`](docs/architecture.md)；桌面端安全边界见 [`docs/desktop-development.md`](docs/desktop-development.md)。

## 必须遵守

### 凭据与数据

- 禁止把 Cookie、AppSecret、AppID、API Key、token 或个人信息写入代码、日志、审计、提交内容或仓库中的明文配置。
- 禁止修改 `.env`。桌面端密钥走 Electron `safeStorage`；后端只从环境变量读取配置。具体映射见 [`docs/configuration.md`](docs/configuration.md)。
- 不编造闲鱼商品、订单、物流、销售额等数据；数据来源和边界以代码实际能力为准。

### 架构与接口

- 适配层不得直接依赖 `service/agent/`；跨层能力走 `service/core/` 协议及依赖注入。详细依赖方向见 [`docs/architecture.md`](docs/architecture.md)。
- 桌面端与后端的运行期契约以 FastAPI `/docs` 为准；先实现并验证后端，再更新前端共享类型和调用方。不得调用或伪造未实现接口，登记表见 [`docs/api-contracts.md`](docs/api-contracts.md)。
- 闲鱼消息收发经过 `service/xianyu/`；会话处于 `paused` 时禁止自动回复；写操作须记录审计。
- 客服回复规则从 `agent/reply-rules.md` 加载并经过护栏检查，不得在代码中另行硬编码。
- 不使用第三方逆向 QQ 协议；不引入个人微信逆向/外挂方案。

### 安全的桌面端实现

- Electron 渲染进程只负责 UI，不得访问文件系统、系统钥匙串、环境变量或 Node API。
- `contextIsolation: true`、`nodeIntegration: false`，preload 仅暴露有类型的显式白名单 API；配置读写 IPC 必须校验 session token。
- 凭据不能进入 Zustand、`localStorage`、`sessionStorage` 或渲染层；错误需映射为用户可读文案。
- 桌面端请求经统一 API client；后端地址不得在组件中硬编码。
- 具体进程边界、IPC、设置页、配置存储和测试约定见 [`docs/desktop-development.md`](docs/desktop-development.md)。

### 变更与验证

- 本目录 `2.0/` 是当前开发版本；`1.0/` 是上一版本归档，只在获得维护者确认后修改。不要在 `1.0/` 中直接开发新功能。
- 修改前先阅读相关文档和实现，检查工作区状态，保留他人已有改动；只做满足任务所需的改动。
- 未经确认不得新增/删除依赖，不得修改 `agent/reply-rules.md`、闲鱼/QQ/企微适配层、会话状态机、后端路由契约、桌面端主进程/preload/IPC、构建配置、`.env.example`、`AGENTS.md`、`README.md`、日志历史或 `.github/` 治理/CI 配置；删除已有文件同样需要确认。
- 不得执行 `git commit`、`git push`、Issue/PR 操作，除非维护者明确授权。不得强推或丢弃他人改动。
- 按改动范围运行相关检查，并准确报告实际结果；未运行的测试不得声称通过。命令见 [`README.md`](README.md) 与桌面端专题文档。
- 每次交付或解决问题，向 [`日志.md`](../日志.md) 追加记录，写明模型、范围、改动、验证、遗留与提交状态；只追加，不覆盖历史。
- 最终说明已完成内容、验证结果和遗留事项。提交与推送按维护者审查流程处理。

## 文档索引

- [系统架构](docs/architecture.md)：模块职责、依赖方向、消息主链路。
- [桌面端开发约定](docs/desktop-development.md)：Electron 进程边界、IPC、安全与测试。
- [配置与密钥](docs/configuration.md)：配置来源、敏感项存储、环境变量映射。
- [API 契约](docs/api-contracts.md)：已实现接口、规划接口及更新顺序。
- [企业微信技术调研](docs/wecom-integration-design.md) 与 [实施任务清单](docs/wecom-implementation-plan.md)：平台边界、后端实现状态与后续任务。
