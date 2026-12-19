# xianyu-custom-agent

**中文** | [English](README.en.md)

本仓库按版本保存闲鱼客服 Agent 的完整源码。当前开发版本是 **3.0**，2.0 为只读基线，1.0 为历史归档。根目录只放项目总览、开发进度总览、协作规则、版本目录和统一交付日志；3.0 的开发步骤见 [`3.0/STEP.MD`](3.0/STEP.MD)。

> 3.0 按维护者授权接入个人微信号和个人微信群，使用独立 Wechaty 桥接进程；1.0/2.0 为只读快照，仍保留各自历史边界。企业微信只支持官方智能机器人、群机器人 webhook 等能力，具体限制见对应版本文档。

## 版本介绍

| 版本 | 状态 | 说明 |
|---|---|---|
| [3.0](3.0/README.md) | 当前开发版本 | 基于 2.0 非 Markdown 文件建立的微信发送开发工作区，详见 [3.0 PROCESS](3.0/PROCESS.md) 与 [3.0 STEP](3.0/STEP.MD)。 |
| [2.0](2.0/README.md) | 只读基线 | 原有 2.0 完整源码快照，不再直接开发。 |
| [1.0](1.0/README.md) | 归档版本 | 历史完整源码快照，仅用于对照旧实现。 |

两个版本各自独立，不要混用它们的环境配置、依赖目录或构建产物。

## 项目简介

项目由 Electron 桌面端和 Python/FastAPI 后端组成，面向闲鱼客服场景：自动读取买家消息并结合商品与会话上下文生成回复，支持回复护栏、人工接管、QQ 群指令、企业微信官方接入、异常告警、每日总结、话术学习和客户档案。

各版本具体已实现与未实现能力请查看 [PROCESS.md](PROCESS.md)（总览）、[2.0/PROCESS.md](2.0/PROCESS.md) 与 [1.0/PROCESS.md](1.0/PROCESS.md)。

## 仓库结构

```text
.
├── README.md                仓库总览（中文）
├── README.en.md             仓库总览（英文）
├── PROCESS.md               全仓库开发进度总览（已实现/未实现/待验证）
├── AGENTS.md                仓库总开发协作规则
├── 日志.md                  全仓库统一交付日志（只追加）
├── .gitignore               根目录本地产物忽略规则
├── 1.0/                     上一版本完整项目
│   ├── README.md / README.en.md
│   ├── PROCESS.md
│   ├── AGENTS.md
│   ├── agent/ desktop/ docs/ scripts/ service/
│   └── .gitignore
└── 2.0/                     当前开发版本完整项目
    ├── README.md / README.en.md
    ├── PROCESS.md
    ├── AGENTS.md
    ├── agent/ desktop/ docs/ scripts/ service/
    └── .gitignore
```

每个版本目录都是可独立运行的项目根：`service/` 为 FastAPI 后端，`desktop/` 为 Electron 桌面端，`agent/` 为回复规则，`docs/` 为本版本专题文档。交付日志只在仓库根目录保留一份，版本目录内不再维护单独的日志文件。

## 快速开始（3.0）

### 2.0

在仓库根目录执行：

```bash
cd 3.0/service
uv sync
cp .env.example .env  # 按需配置 LLM；不要将密钥提交到仓库
uv run uvicorn main:app --reload --port 10086
```

桌面端：

```bash
cd 3.0/desktop
pnpm install
pnpm dev
```

默认 `XIANYU_BACKEND=mock`，无需真实闲鱼登录态即可本地开发。3.0 个人微信号/个人微信群通知与入站指令使用独立 Wechaty 桥接进程，桌面端已提供个人微信配置/状态、发送白名单、共享防冲突统计以及桥接启动/停止、本机扫码登录和退出登录入口，详见 [3.0 个人微信接入](3.0/docs/wechat-personal.md) 和 [3.0 STEP](3.0/STEP.MD)。

### 1.0

在仓库根目录执行：

```bash
cd 1.0/service
uv sync
cp .env.example .env
uv run uvicorn main:app --reload --port 8000
```

桌面端从 `1.0/desktop` 安装和启动。

## 测试与检查

对当前开发版本 3.0：

```bash
cd 3.0/service
uv run ruff check .
uv run mypy .
uv run pytest
```

```bash
cd 3.0/desktop
pnpm lint
pnpm tsc --noEmit
pnpm test
```

1.0 的检查命令与 2.0 相同，只是目录改为 `1.0/...`。只运行与改动相关的检查，并如实报告实际结果。

## 文档入口

- [开发进度总览 PROCESS.md](PROCESS.md)（[3.0 进度](3.0/PROCESS.md) | [2.0 基线](2.0/PROCESS.md) | [1.0 归档](1.0/PROCESS.md)）
- [3.0 总开发步骤](3.0/STEP.MD)
- [2.0 README](2.0/README.md)（[English](2.0/README.en.md)）与 [2.0 AGENTS](2.0/AGENTS.md)
- [2.0 系统架构](2.0/docs/architecture.md)、[配置与密钥](2.0/docs/configuration.md)、[API 契约](2.0/docs/api-contracts.md)
- [2.0 企业微信调研](2.0/docs/wecom-integration-design.md) 与 [实施清单](2.0/docs/wecom-implementation-plan.md)
- [1.0 README](1.0/README.md)（[English](1.0/README.en.md)）与 [1.0 AGENTS](1.0/AGENTS.md)
- [统一交付日志](日志.md)

## 版本维护约定

- `2.0/` 是当前开发版本；`1.0/` 是归档版本，仅用于对照和回退。修改 `1.0/` 前须得到维护者明确确认。
- 各版本在自己的目录内维护 README、PROCESS、AGENTS、专题文档和运行配置；不要把一个版本的配置或构建产物复制到另一个版本。
- 每次交付、问题修复或版本迁移都向根目录的 [日志.md](日志.md) 追加记录，不覆盖历史；版本目录内不再新增日志文件。
- 具体开发规则以所在版本的 `AGENTS.md` 为准，敏感凭据、`.env` 和历史提交仍按各版本规则处理。
