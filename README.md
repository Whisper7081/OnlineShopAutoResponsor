# xianyu-custom-agent

**中文** | [English](README.en.md)

面向闲鱼客服场景的桌面端 + FastAPI 多渠道 Agent 工作台。仓库按版本隔离保存完整源码：当前唯一活跃开发版本为 **`3.0/`**，`2.0/` 与 `1.0/` 作为只读快照保留。

> **架构演进方向**：基于 `3.0/service/core/channel.py` 与 `3.0/service/agent/` 既有骨架，正在分 3 阶段补齐 AstrBot 风格 Agent 驱动架构（统一寻址 `UMO` + `AdapterManager`、统一消息管线 `Pipeline`、受控 `Tool-Calling` Agent、配置 `Schema` 驱动桌面端）。详见 [3.0/TECH.md](3.0/TECH.md) 与 [3.0/PROCESS.md](3.0/PROCESS.md)。

## 版本概览

| 版本 | 状态 | 说明 |
|---|---|---|
| [`3.0/`](3.0/README.md) | **当前开发版本** | 唯一活跃工作区；含闲鱼、QQ 官方 Bot、企业微信、个人微信（本机 4.x `wechat_pc/` 方向）、Electron 桌面端 UI 改版及 AstrBot 架构演进。 |
| [`2.0/`](2.0/README.md) | 只读基线 | 原 2.0 完整源码快照，严禁修改。 |
| [`1.0/`](1.0/README.md) | 历史归档 | 原 1.0 完整源码快照，仅作对照。 |

各版本环境、依赖目录与构建产物相互独立，禁止混用。

## 仓库结构

```text
.
├── README.md          仓库总览（中文）
├── README.en.md       仓库总览（英文）
├── AGENTS.md          仓库总开发协作规则（硬性约束）
├── PROCESS.md         全仓库开发进度总览
├── 日志.md            全仓库统一交付日志（只追加）
├── 3.0/               当前唯一活跃开发工作区
│   ├── README.md      3.0 概览与快速开始
│   ├── AGENTS.md      3.0 协作与架构规则
│   ├── PROCESS.md     3.0 开发进度（已实现 / 待验证 / 规划中）
│   ├── KNOWLEDGE.md   3.0 领域知识、术语表与业务规则
│   ├── TECH.md        3.0 技术架构与 AstrBot 改造规格
│   ├── STEP.MD        个人微信板块分步记录
│   ├── agent/         客服回复规则（reply-rules.md）
│   ├── desktop/       Electron + React + TypeScript 桌面端
│   ├── service/       Python / FastAPI 后端
│   └── docs/          各专题文档
├── 2.0/               只读基线快照
└── 1.0/               只读归档快照
```

## 快速开始（3.0）

### 后端（Python 3.11+ / uv）

```bash
cd 3.0/service
uv sync
cp .env.example .env  # 按需配置 LLM 与渠道；禁止提交密钥
uv run uvicorn main:app --reload --port 10086
```

默认 `XIANYU_BACKEND=mock`，无需真实闲鱼登录态即可本地开发与离线测试。

### 桌面端（Node.js / pnpm）

```bash
cd 3.0/desktop
pnpm install
pnpm dev
```

桌面端敏感凭据经 Electron `safeStorage` 加密存储，通过子进程环境变量注入后端；渲染进程不接触密钥。

## 验证与检查（3.0）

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

## 文档导航

| 主题 | 文档 |
|---|---|
| 协作与安全硬规则 | [AGENTS.md](AGENTS.md) · [3.0/AGENTS.md](3.0/AGENTS.md) |
| 开发进度与路线图 | [PROCESS.md](PROCESS.md) · [3.0/PROCESS.md](3.0/PROCESS.md) |
| 3.0 项目入口 | [3.0/README.md](3.0/README.md) · [3.0/STEP.MD](3.0/STEP.MD) |
| 3.0 领域知识与术语 | [3.0/KNOWLEDGE.md](3.0/KNOWLEDGE.md) |
| 3.0 技术架构与改造规格 | [3.0/TECH.md](3.0/TECH.md) |
| 专题设计文档 | [3.0/docs/architecture.md](3.0/docs/architecture.md) · [api-contracts.md](3.0/docs/api-contracts.md) · [configuration.md](3.0/docs/configuration.md) · [wechat-pc-integration-design.md](3.0/docs/wechat-pc-integration-design.md) |
| 统一交付日志 | [日志.md](日志.md) |

## 维护约定

- 所有新开发仅在 `3.0/` 进行；不得修改 `1.0/` 或 `2.0/`。
- 交付日志仅保留在根目录 [`日志.md`](日志.md)，每次交付按追加方式记录。
- 未经维护者明确授权，不得执行 `git commit`、`git push`、Issue/PR 操作或新增/删除依赖。
