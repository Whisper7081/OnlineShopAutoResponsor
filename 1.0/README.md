# xianyu-custom-agent

**中文** | [English](README.en.md)

Electron 桌面端与 Python 后端组成的闲鱼客服 Agent：根据商品与会话上下文生成回复，支持人工接管、QQ 群通知与指令、异常告警、每日总结和客户档案。

> QQ 官方 Bot 与闲鱼处理链路已实现。企业微信目前只有调研和规划，代码尚未实现。个人微信/微信群没有官方 Bot 接入方案，本项目不采用逆向或外挂方式。

## 当前能力

- 闲鱼消息自动回复、回复护栏与人工暂停/恢复。
- QQ 官方 Bot：群消息接入、`pause` / `resume` / `status` / `reply` / `note` / `copysend` / `help` 指令、通知和可选群答疑。
- Electron 桌面端：登录态、会话、告警、系统设置、商品资料和学习档案等页面。
- 本地学习与监控：每日总结、话术沉淀、客户档案、高频问题与告警。

实际平台限制、未完成事项和风险见下方专题文档。不要将规划能力理解为当前可配置或可用功能。

## 快速开始

后端（Python 3.11+、uv）：

```bash
cd service
uv sync
cp .env.example .env  # 按需配置 LLM；不要将密钥提交到仓库
uv run uvicorn main:app --reload --port 8000
```

默认 `XIANYU_BACKEND=mock`，无需真实闲鱼登录态即可做本地开发。QQ 通道可选；使用前请先看 QQ Bot 配置说明。

桌面端（Node.js、pnpm）：

```bash
cd desktop
pnpm install
pnpm dev
```

桌面端会启动本地后端。敏感配置由 Electron `safeStorage` 加密保存；桌面端开发与安全规则见 [`docs/desktop-development.md`](docs/desktop-development.md)。

Windows 打包：先运行 `powershell -ExecutionPolicy Bypass -File service\scripts\build_backend.ps1`，再于 `desktop/` 下运行 `pnpm run package:dir` 或 `pnpm run package:win`。

## 测试与检查

```bash
cd service
uv run ruff check .
uv run mypy .
uv run pytest
```

```bash
cd desktop
pnpm lint
pnpm tsc --noEmit
pnpm test
```

只运行与改动相关的检查，并在交付时说明实际执行结果。

## 企业微信 / 微信规划

当前 QQ 能力的官方迁移候选是企业微信智能机器人 API 模式的 WebSocket 长连接；企业微信群机器人 webhook 只能发通知、不能收群消息。群聊媒体能力、外部群支持和主动推送条件均有限制，无法完整复刻 QQ 的群内图片操作。个人微信/微信群不接入。全部方案均未实现，配置项不生效。

- [企业微信接入技术调研](docs/wecom-integration-design.md)
- [企业微信实施任务清单](docs/wecom-implementation-plan.md)

## 文档

| 文档 | 内容 |
|---|---|
| [系统架构](docs/architecture.md) | 模块职责、依赖方向与消息链路 |
| [桌面端开发约定](docs/desktop-development.md) | Electron 进程隔离、安全与开发命令 |
| [配置与密钥](docs/configuration.md) | 配置来源、密钥存储与环境变量 |
| [API 契约](docs/api-contracts.md) | 后端路由登记和契约更新要求 |
| [QQ Bot](docs/qq-bot.md) | QQ 平台配置、指令、事件接入及排障 |
| [闲鱼登录与环境](docs/xianyu-setup.md) | 闲鱼通道配置与本地登录 |
| [LLM 供应商](docs/llm-providers.md) | 多供应商设置和故障转移 |
| [学习模块](docs/learning.md) | 每日总结、话术库与客户档案 |
| [开发计划](docs/development-plan.md) | 项目进度快照与后续事项 |
| [代理协作规则](AGENTS.md) | 必须遵守的仓库约定 |
| [交付日志](../日志.md) | 变更、验证与遗留记录 |

## 项目结构

```text
agent/reply-rules.md   客服回复规则
service/               FastAPI 后端：闲鱼、QQ、Agent、会话、学习、监控
desktop/               Electron + React 桌面端
docs/                  架构、开发与平台专题文档
```

本目录是 1.0 版本的独立项目根；当前开发版本为仓库的 [`../2.0/`](../2.0/)，统一交付日志见 [`../日志.md`](../日志.md)。

企业微信适配器 `service/wecom/` 在 1.0 中尚未创建。

## 维护与交付

改动经维护者审查后再提交；推送远端须获得维护者明确同意。每次交付在 [`日志.md`](../日志.md) 追加记录。提交前检查命令、日志格式和分支约定以 [`AGENTS.md`](AGENTS.md) 为准。
