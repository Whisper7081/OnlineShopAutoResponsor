# xianyu-custom-agent

**English** | [中文](README.md)

## Xianyu customer service 3.0 · AstrBot quick start

[English guide](3.0/astrbot_plugin_xianyu_shop/README.en.md) · [中文使用指南](3.0/astrbot_plugin_xianyu_shop/README.md) · [Downloads and releases](https://github.com/Whisper7081/OnlineShopAutoResponsor/releases)

| Your setup | File to use | How to start |
|---|---|---|
| New installation on Windows x64 | `backend-3.0-astrbot-win-x64.zip` | Extract the entire ZIP, run `backend/backend.exe`, keep the console open and visit the [AstrBot WebUI](http://127.0.0.1:6185/) |
| Existing AstrBot installation | `astrbot_plugin_xianyu_shop.zip` | Upload the ZIP in the plugin manager and enable 闲鱼店铺客服 |

The Windows build downloads Python and dependencies on first launch. Follow the guide to connect a staff chat and try a simulated inquiry in `mock` mode. Stop other auto-responders for the same shop before going live.

**Using the legacy desktop app?** Keep `backend-3.0-win-x64.zip` for the original Electron client. The AstrBot edition uses its own WebUI and does not expose the legacy FastAPI endpoints. Extract the two Windows packages to separate directories.

This repository keeps the complete source of the Xianyu customer-service agent by version. The current development version is **3.0**. Version 2.0 is a read-only baseline and 1.0 is archived. See the [3.0 development steps](3.0/STEP.MD).

> The legacy 3.0 desktop app uses a separate Wechaty bridge for personal WeChat accounts and groups. WeCom support uses official intelligent bots, group robot webhooks and related official interfaces. See the documentation for each version for platform limits.

## Version overview

| Version | Status | Summary |
|---|---|---|
| [3.0](3.0/README.md) | Current development version | Native AstrBot plugin and legacy desktop app. See [3.0 progress](3.0/PROCESS.md) and [development steps](3.0/STEP.MD). |
| [2.0](2.0/README.en.md) | Read-only baseline | Original 2.0 snapshot. See [2.0 progress](2.0/PROCESS.md). |
| [1.0](1.0/README.en.md) | Archived version | Complete snapshot of the previous version for comparison, rollback, or reproducing older behavior; see [1.0 PROCESS](1.0/PROCESS.md). |

The versions are independent; do not mix their environment files, dependencies, or build artifacts.

## Project overview

AstrBot handles messages, conversation history and model calls. The Xianyu plugin connects the shop, applies product rules, checks replies, supports staff handoff and sends alerts.

The legacy Electron desktop app uses a Python/FastAPI backend. It generates replies from item and conversation context and supports reply guardrails, human takeover, QQ group commands, official WeCom integration, anomaly alerts, daily summaries, response learning and buyer records.

For implementation progress, see [PROCESS.md](PROCESS.md) (overview), [3.0/PROCESS.md](3.0/PROCESS.md), [2.0/PROCESS.md](2.0/PROCESS.md) and [1.0/PROCESS.md](1.0/PROCESS.md).

## Repository layout

```text
.
├── README.md                repository overview (Chinese)
├── README.en.md             repository overview (English)
├── PROCESS.md               development progress overview (implemented / pending)
├── AGENTS.md                root-level collaboration rules
├── 日志.md                  shared delivery log for the whole repository (append only)
├── .gitignore               ignore rules for root-level local artifacts
├── 1.0/                     archived version
├── 2.0/                     read-only baseline
└── 3.0/                     current development version
    ├── README.md
    ├── astrbot_plugin_xianyu_shop/   Xianyu plugin and bilingual guides
    ├── astrbot_tests/                offline plugin tests
    ├── PROCESS.md
    ├── AGENTS.md
    ├── agent/ desktop/ docs/ scripts/ service/
    └── .gitignore
```

Each version directory is an independent project root: `service/` is the FastAPI backend, `desktop/` is the Electron app, `agent/` contains reply rules, and `docs/` contains that version's topic documentation. The delivery log exists only at the repository root; version directories do not keep separate log files.

## Run the legacy desktop app from source

### 3.0 Electron and FastAPI

From the repository root:

```bash
cd 3.0/service
uv sync
cp .env.example .env  # configure the LLM as needed; never commit secrets
uv run uvicorn main:app --reload --port 10086
```

Desktop:

```bash
cd 3.0/desktop
pnpm install
pnpm dev
```

The default is `XIANYU_BACKEND=mock`, so local development works without a real Xianyu login. For the optional Wechaty bridge, see the [3.0 personal WeChat guide in Chinese](3.0/docs/wechat-personal.md).

### 1.0

From the repository root:

```bash
cd 1.0/service
uv sync
cp .env.example .env
uv run uvicorn main:app --reload --port 8000
```

Install and start the desktop app from `1.0/desktop`.

## Tests and checks

See the [English guide](3.0/astrbot_plugin_xianyu_shop/README.en.md) for offline AstrBot plugin tests. These commands check the legacy 3.0 FastAPI service and Electron app.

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

The 1.0 checks use the same commands with `1.0/...` directories. Run the checks relevant to your change and report what you actually ran.

## Documentation

- [Development progress overview PROCESS.md](PROCESS.md) ([3.0 progress](3.0/PROCESS.md) | [2.0 baseline](2.0/PROCESS.md) | [1.0 archive](1.0/PROCESS.md))
- [3.0 development steps](3.0/STEP.MD)
- [2.0 README](2.0/README.en.md) ([中文](2.0/README.md)) and [2.0 AGENTS](2.0/AGENTS.md)
- [2.0 architecture](2.0/docs/architecture.md), [configuration and secrets](2.0/docs/configuration.md), and [API contracts](2.0/docs/api-contracts.md)
- [2.0 WeCom research](2.0/docs/wecom-integration-design.md) and [implementation plan](2.0/docs/wecom-implementation-plan.md)
- [1.0 README](1.0/README.en.md) ([中文](1.0/README.md)) and [1.0 AGENTS](1.0/AGENTS.md)
- [Shared delivery log](日志.md)

## Version maintenance

- All new development takes place in `3.0/`. Both `2.0/` and `1.0/` remain read-only snapshots.
- Keep each version's README, PROCESS, AGENTS, topic docs, and runtime configuration inside its own directory. Do not copy one version's configuration or build artifacts into the other.
- Append every delivery, fix, or repository migration to the root [日志.md](日志.md); never overwrite history. Do not add separate log files under version directories.
- Follow the `AGENTS.md` inside the version you are changing. Secret handling, `.env`, and history rules remain in force for all versions.
