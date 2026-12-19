# xianyu-custom-agent

**中文** | [English](README.en.md)

Electron 桌面端与 Python 后端组成的闲鱼客服 Agent：根据商品与会话上下文生成回复，支持人工接管、QQ 群通知与指令、企业微信后端、异常告警、每日总结和客户档案。

> 闲鱼处理链路、QQ 官方 Bot 和桌面端已实现。企业微信 2.0 后端已接入官方智能机器人 WebSocket 长连接、群机器人 webhook 通知与 URL 回调模式，桌面端设置页提供「企业微信 Bot 配置」Tab（敏感凭据经 `safeStorage` 加密）。个人微信/微信群没有官方 Bot 接入方案，本项目不采用逆向或外挂方式。

## 当前能力

- 闲鱼消息自动回复、回复护栏与人工暂停/恢复。
- QQ 官方 Bot：群消息接入、`pause` / `resume` / `status` / `reply` / `note` / `copysend` / `help` 指令、通知和可选群答疑。
- 企业微信后端：智能机器人 API 模式长连接、目标内部群 `@` 消息进入共享指令派发器、群机器人 webhook 与机器人主动推送通知、`/api/wecom/status` 和 `wecom_check.py` 自检。
- Electron 桌面端：登录态、会话、告警、系统设置、商品资料和学习档案等页面；多供应商 LLM 支持独立 API Key 注入。
- 本地学习与监控：每日总结、话术沉淀、客户档案、高频问题与告警。

企业微信只支持企业内部群；群聊只接收文本/图文混排，外部群不支持。群机器人图片通知、智能机器人图片/文件发送与 URL 回调模式已实现；群内图片 `copysend` 受平台群聊入站限制、尚待真实群验证，微信 1 对 1 通道（P3）尚未实现。实际平台限制与后续计划见下方专题文档。

## 快速开始

后端（Python 3.11+、uv）：

```bash
cd service
uv sync
cp .env.example .env  # 按需配置；不要将密钥提交到仓库
uv run uvicorn main:app --reload --port 8000
```

默认 `XIANYU_BACKEND=mock`，无需真实闲鱼登录态即可做本地开发。QQ 和企业微信通道均为可选；使用前请先阅读对应配置说明。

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

## 企业微信后端

企业微信后端使用官方智能机器人 API 模式 WebSocket 长连接，配置 `WECOM_BOT_ID`、`WECOM_BOT_SECRET`、`WECOM_TARGET_CHAT_ID` 后启用。群消息只处理目标内部群，经 `WECOM_ADMIN_USER_IDS` 白名单进入共享 `core` 指令派发器；重复 `msgid` 会被丢弃。

只配置 `WECOM_WEBHOOK_URL` 时仅启用告警/捞人/定制通知，不启用指令；同时配置时由 `WECOM_NOTIFY_TRANSPORT` 选择 webhook、智能机器人主动推送或自动选择。状态可通过 `GET /api/wecom/status` 查看，自检脚本为 `service/scripts/wecom_check.py`。

企业微信真实内部群联调与群内图片 `copysend` 的平台限制验证仍待完成，微信 1 对 1 通道（P3）尚未实现；个人微信/微信群不接入。平台边界、配置与验证清单见：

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
| [企业微信调研](docs/wecom-integration-design.md) | 平台能力边界、协议与限制 |
| [企业微信实施清单](docs/wecom-implementation-plan.md) | 已完成与待办事项 |
| [闲鱼登录与环境](docs/xianyu-setup.md) | 闲鱼通道配置与本地登录 |
| [LLM 供应商](docs/llm-providers.md) | 多供应商设置和故障转移 |
| [学习模块](docs/learning.md) | 每日总结、话术库与客户档案 |
| [开发计划](docs/development-plan.md) | 项目进度快照与后续事项 |
| [代理协作规则](AGENTS.md) | 必须遵守的版本内规则 |
| [交付日志](../日志.md) | 仓库统一变更、验证与遗留记录 |

## 项目结构

本目录是 2.0 版本的独立项目根：

```text
agent/reply-rules.md   客服回复规则
service/               FastAPI 后端：闲鱼、QQ、企微、Agent、会话、学习、监控
desktop/               Electron + React 桌面端
docs/                  架构、开发与平台专题文档
```

仓库根目录的统一交付日志是 [`../日志.md`](../日志.md)；1.0 版本归档在 [`../1.0/`](../1.0/)。

## 维护与交付

改动经维护者审查后再提交；推送远端须获得维护者明确同意。每次交付在仓库根目录的 [`../日志.md`](../日志.md) 追加记录。提交前检查命令、日志格式和仓库约定以本目录的 [`AGENTS.md`](AGENTS.md) 与根目录总览为准。
