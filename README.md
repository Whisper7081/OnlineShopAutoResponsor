# xianyu-custom-agent

**中文** | [English](README.en.md)

本仓库按版本保存闲鱼客服 Agent 的完整源码。当前开发版本是 **2.0**，上一版本归档在 **1.0**。根目录只放项目总览、版本目录和统一交付日志；各版本自己的 README、AGENTS 与专题文档位于对应版本目录内。

> 本仓库只接入平台官方能力。个人微信、个人微信群没有官方 Bot API，不使用逆向、外挂或模拟客户端方案。企业微信只支持官方智能机器人、群机器人 webhook 等能力，具体限制见 2.0 文档。

## 版本介绍

| 版本 | 状态 | 说明 |
|---|---|---|
| [2.0](2.0/README.md) | 当前开发版本 | 在闲鱼自动回复、QQ 官方 Bot、桌面端、学习与监控基础上，新增企业微信后端 P1：智能机器人 WebSocket 长连接、共享指令派发、群机器人 webhook 与机器人主动通知、`/api/wecom/status`、`wecom_check.py` 和离线测试；桌面端新增多供应商独立 API Key 注入。 |
| [1.0](1.0/README.md) | 归档版本 | 上一版完整源码快照，保留闲鱼自动回复、QQ 官方 Bot、桌面端、学习与监控等原有能力；不包含 2.0 的企业微信后端和多供应商独立 API Key 改动。 |

版本选择建议：日常开发和部署使用 **2.0**；需要对照旧实现、回退或复现旧行为时使用 **1.0**。两个版本各自独立，不要混用它们的环境配置、依赖目录或构建产物。

## 项目简介

项目由 Electron 桌面端和 Python/FastAPI 后端组成，面向闲鱼客服场景：自动读取买家消息并结合商品与会话上下文生成回复，支持回复护栏、人工接管、QQ 群指令、异常告警、每日总结、话术学习和客户档案。

### 2.0 当前能力

- 闲鱼消息自动回复、回复护栏、人工暂停/恢复与会话状态机。
- QQ 官方 Bot：WebSocket/webhook 接入，`pause` / `resume` / `status` / `reply` / `note` / `copysend` / `help` 指令，自然语言提议、群答疑及通知。
- 企业微信后端 P1：智能机器人 API 模式长连接；目标内部群的 @ 消息进入共享指令派发器；群机器人 webhook 通知与智能机器人主动推送；状态接口和自检脚本。
- Electron 桌面端：登录态、会话监控、告警、系统设置、商品资料、学习与客户档案页面；支持多供应商 LLM 独立 API Key 注入。
- 本地学习与监控：每日总结、话术库、客户档案、异常识别、议价频率和高频问题聚合。

企业微信 2.0 只完成 P1 后端；企微桌面端设置页、群内媒体转发、URL 回调模式和微信 1 对 1 通道尚未实现。外部群、个人微信群不在官方能力范围内。

## 仓库结构

```text
.
├── README.md                仓库总览（中文）
├── README.en.md             仓库总览（英文）
├── 日志.md                  全仓库统一交付日志（只追加）
├── .gitignore               根目录本地产物忽略规则
├── 1.0/                     上一版本完整项目
│   ├── README.md / README.en.md
│   ├── AGENTS.md
│   ├── agent/ desktop/ docs/ scripts/ service/
│   └── .gitignore
└── 2.0/                     当前开发版本完整项目
    ├── README.md / README.en.md
    ├── AGENTS.md
    ├── agent/ desktop/ docs/ scripts/ service/
    └── .gitignore
```

每个版本目录都是可独立运行的项目根：`service/` 为 FastAPI 后端，`desktop/` 为 Electron 桌面端，`agent/` 为回复规则，`docs/` 为本版本专题文档。交付日志只在仓库根目录保留一份，版本目录内不再维护单独的日志文件。

## 快速开始

### 2.0

在仓库根目录执行：

```bash
cd 2.0/service
uv sync
cp .env.example .env  # 按需配置 LLM；不要将密钥提交到仓库
uv run uvicorn main:app --reload --port 8000
```

桌面端：

```bash
cd 2.0/desktop
pnpm install
pnpm dev
```

默认 `XIANYU_BACKEND=mock`，无需真实闲鱼登录态即可本地开发。QQ 和企业微信通道均为可选；启用前先阅读 [2.0 README](2.0/README.md) 中的对应说明。

### 1.0

在仓库根目录执行：

```bash
cd 1.0/service
uv sync
cp .env.example .env
uv run uvicorn main:app --reload --port 8000
```

桌面端从 `1.0/desktop` 安装和启动。1.0 的企业微信仅有调研与规划文档，没有企微后端实现。

## 测试与检查

对当前开发版本 2.0：

```bash
cd 2.0/service
uv run ruff check .
uv run mypy .
uv run pytest
```

```bash
cd 2.0/desktop
pnpm lint
pnpm tsc --noEmit
pnpm test
```

1.0 的检查命令与 2.0 相同，只是目录改为 `1.0/...`。只运行与改动相关的检查，并如实报告实际结果。

## 文档入口

- [2.0 README](2.0/README.md)（[English](2.0/README.en.md)）与 [2.0 AGENTS](2.0/AGENTS.md)
- [2.0 系统架构](2.0/docs/architecture.md)、[配置与密钥](2.0/docs/configuration.md)、[API 契约](2.0/docs/api-contracts.md)
- [2.0 企业微信调研](2.0/docs/wecom-integration-design.md) 与 [实施清单](2.0/docs/wecom-implementation-plan.md)
- [1.0 README](1.0/README.md)（[English](1.0/README.en.md)）与 [1.0 AGENTS](1.0/AGENTS.md)
- [统一交付日志](日志.md)

## 版本维护约定

- `2.0/` 是当前开发版本；`1.0/` 是归档版本，仅用于对照和回退。修改 `1.0/` 前须得到维护者明确确认。
- 各版本在自己的目录内维护 README、AGENTS、专题文档和运行配置；不要把一个版本的配置或构建产物复制到另一个版本。
- 每次交付、问题修复或版本迁移都向根目录的 [日志.md](日志.md) 追加记录，不覆盖历史；版本目录内不再新增日志文件。
- 具体开发规则以所在版本的 `AGENTS.md` 为准，敏感凭据、`.env` 和历史提交仍按各版本规则处理。
