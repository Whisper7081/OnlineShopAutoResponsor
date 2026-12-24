# xianyu-custom-agent

**中文** | [English](README.en.md)

## 闲鱼客服 3.0 · AstrBot 快速开始

[中文使用指南](3.0/astrbot_plugin_xianyu_shop/README.md) · [English guide](3.0/astrbot_plugin_xianyu_shop/README.en.md) · [下载与版本记录](https://github.com/Whisper7081/OnlineShopAutoResponsor/releases)

| 使用场景 | 选择的文件 | 启动方式 |
|---|---|---|
| Windows x64 新用户 | `backend-3.0-astrbot-win-x64.zip` | 完整解压，运行 `backend/backend.exe`，保留控制台窗口，打开 [AstrBot WebUI](http://127.0.0.1:6185/) |
| 已有 AstrBot | `astrbot_plugin_xianyu_shop.zip` | 在插件管理中上传 ZIP 并启用「闲鱼店铺客服」 |

Windows 版首次启动需要联网下载 Python 和依赖。按指南配置运营会话，先用 `mock` 试接一条咨询。切换到真实店铺前，停用同店铺的其他自动回复程序。

**旧版兼容性**　AstrBot 版通过 WebUI 管理，无法连接旧 Electron 客户端，也不提供旧 FastAPI 接口。需要沿用旧桌面端时，请使用原配的 `backend-3.0-win-x64.zip`。两个 Windows 包请分开解压。

本仓库按版本保存闲鱼客服 Agent 的完整源码。当前开发版本是 **3.0**，2.0 为只读基线，1.0 为历史归档。3.0 的开发步骤见 [`3.0/STEP.MD`](3.0/STEP.MD)。

> 3.0 按维护者授权接入个人微信号和个人微信群，使用独立 Wechaty 桥接进程；1.0/2.0 为只读快照，仍保留各自历史边界。企业微信只支持官方智能机器人、群机器人 webhook 等能力，具体限制见对应版本文档。

## 版本介绍

| 版本 | 状态 | 说明 |
|---|---|---|
| [3.0](3.0/README.md) | 当前开发版本 | AstrBot 原生插件与保留的旧版桌面端，详见 [3.0 PROCESS](3.0/PROCESS.md) 与 [3.0 STEP](3.0/STEP.MD)。 |
| [2.0](2.0/README.md) | 只读基线 | 原有 2.0 完整源码快照，不再直接开发。 |
| [1.0](1.0/README.md) | 归档版本 | 历史完整源码快照，仅用于对照旧实现。 |

各版本独立，请勿混用环境配置、依赖目录或构建产物。

## 项目简介

AstrBot 负责消息、会话和模型调用。闲鱼插件处理店铺收发、商品规则、回复检查、人工接管和运营通知。

旧版 Electron 桌面端搭配 Python/FastAPI 后端，可结合商品与会话上下文生成回复，支持回复护栏、人工接管、QQ 群指令、企业微信官方接入、异常告警、每日总结、话术学习和客户档案。

各版本的实现进度请查看 [PROCESS.md](PROCESS.md)（总览）、[3.0/PROCESS.md](3.0/PROCESS.md)、[2.0/PROCESS.md](2.0/PROCESS.md) 与 [1.0/PROCESS.md](1.0/PROCESS.md)。

## 仓库结构

```text
.
├── README.md                仓库总览（中文）
├── README.en.md             仓库总览（英文）
├── PROCESS.md               全仓库开发进度总览（已实现/未实现/待验证）
├── AGENTS.md                仓库总开发协作规则
├── 日志.md                  全仓库统一交付日志（只追加）
├── .gitignore               根目录本地产物忽略规则
├── 1.0/                     历史归档
├── 2.0/                     只读基线
└── 3.0/                     当前开发版本
    ├── README.md
    ├── astrbot_plugin_xianyu_shop/   闲鱼客服插件和中英文使用指南
    ├── astrbot_tests/                插件离线测试
    ├── PROCESS.md
    ├── AGENTS.md
    ├── agent/ desktop/ docs/ scripts/ service/
    └── .gitignore
```

每个版本目录都是可独立运行的项目根：`service/` 为 FastAPI 后端，`desktop/` 为 Electron 桌面端，`agent/` 为回复规则，`docs/` 为本版本专题文档。交付日志只在仓库根目录保留一份，版本目录内不再维护单独的日志文件。

## 旧版桌面端源码启动

### 3.0 Electron 与 FastAPI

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

AstrBot 插件的离线测试见[中文使用指南](3.0/astrbot_plugin_xianyu_shop/README.md)。以下命令检查 3.0 原有的 FastAPI 服务和 Electron 桌面端。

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

- 新开发集中在 `3.0/`，`2.0/` 和 `1.0/` 仅保留为只读快照。
- 各版本在自己的目录内维护 README、PROCESS、AGENTS、专题文档和运行配置；不要把一个版本的配置或构建产物复制到另一个版本。
- 每次交付、问题修复或版本迁移都向根目录的 [日志.md](日志.md) 追加记录，不覆盖历史；版本目录内不再新增日志文件。
- 具体开发规则以所在版本的 `AGENTS.md` 为准，敏感凭据、`.env` 和历史提交仍按各版本规则处理。
