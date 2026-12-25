# xianyu-custom-agent

**English** | [中文](README.md)

This repository keeps the complete source of the Xianyu customer-service agent by version. The current development version is **2.0**; the previous version is archived under **1.0**. The repository root contains only the project overview, progress summary, collaboration rules, version directories, and the shared delivery log. Each version keeps its own README, PROCESS, AGENTS rules, and topic documentation inside its directory.

> This repository uses only official platform capabilities. Personal WeChat and personal WeChat groups have no official bot API, so reverse-engineered, hooked, or simulated clients are not used. WeCom support is limited to official intelligent bots, group robot webhooks, and related official interfaces; see the 2.0 documentation for platform limits.

## Version overview

| Version | Status | Summary |
|---|---|---|
| [2.0](2.0/README.en.md) | Current development version | Active version for development and deployment; see [2.0 PROCESS](2.0/PROCESS.md). |
| [1.0](1.0/README.en.md) | Archived version | Complete snapshot of the previous version for comparison, rollback, or reproducing older behavior; see [1.0 PROCESS](1.0/PROCESS.md). |

The versions are independent; do not mix their environment files, dependencies, or build artifacts.

## Project overview

The project combines an Electron desktop app with a Python/FastAPI backend for Xianyu customer service: it reads buyer messages, generates replies from item and conversation context, and supports reply guardrails, human takeover, QQ group commands, official WeCom integration, anomaly alerts, daily summaries, response learning, and buyer records.

For implemented vs. unimplemented capabilities per version, see [PROCESS.md](PROCESS.md) (overview), [2.0/PROCESS.md](2.0/PROCESS.md), and [1.0/PROCESS.md](1.0/PROCESS.md).

## Repository layout

```text
.
├── README.md                repository overview (Chinese)
├── README.en.md             repository overview (English)
├── PROCESS.md               development progress overview (implemented / pending)
├── AGENTS.md                root-level collaboration rules
├── 日志.md                  shared delivery log for the whole repository (append only)
├── .gitignore               ignore rules for root-level local artifacts
├── 1.0/                     complete previous version
│   ├── README.md / README.en.md
│   ├── PROCESS.md
│   ├── AGENTS.md
│   ├── agent/ desktop/ docs/ scripts/ service/
│   └── .gitignore
└── 2.0/                     complete current development version
    ├── README.md / README.en.md
    ├── PROCESS.md
    ├── AGENTS.md
    ├── agent/ desktop/ docs/ scripts/ service/
    └── .gitignore
```

Each version directory is an independent project root: `service/` is the FastAPI backend, `desktop/` is the Electron app, `agent/` contains reply rules, and `docs/` contains that version's topic documentation. The delivery log exists only at the repository root; version directories do not keep separate log files.

## Quick start

### 2.0

From the repository root:

```bash
cd 2.0/service
uv sync
cp .env.example .env  # configure the LLM as needed; never commit secrets
uv run uvicorn main:app --reload --port 10086
```

Desktop:

```bash
cd 2.0/desktop
pnpm install
pnpm dev
```

The default is `XIANYU_BACKEND=mock`, so local development works without a real Xianyu login. QQ and WeCom are optional channels; read the [2.0 README](2.0/README.en.md) before enabling them.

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

For the current 2.0 version:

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

The 1.0 checks use the same commands with `1.0/...` directories. Run the checks relevant to your change and report what you actually ran.

## Documentation

- [Development progress overview PROCESS.md](PROCESS.md) ([2.0 progress](2.0/PROCESS.md) | [1.0 progress](1.0/PROCESS.md))
- [2.0 README](2.0/README.en.md) ([中文](2.0/README.md)) and [2.0 AGENTS](2.0/AGENTS.md)
- [2.0 architecture](2.0/docs/architecture.md), [configuration and secrets](2.0/docs/configuration.md), and [API contracts](2.0/docs/api-contracts.md)
- [2.0 WeCom research](2.0/docs/wecom-integration-design.md) and [implementation plan](2.0/docs/wecom-implementation-plan.md)
- [1.0 README](1.0/README.en.md) ([中文](1.0/README.md)) and [1.0 AGENTS](1.0/AGENTS.md)
- [Shared delivery log](日志.md)

## Version maintenance

- `2.0/` is the current development version; `1.0/` is archived for comparison and rollback. Changes to `1.0/` require explicit maintainer approval.
- Keep each version's README, PROCESS, AGENTS, topic docs, and runtime configuration inside its own directory. Do not copy one version's configuration or build artifacts into the other.
- Append every delivery, fix, or repository migration to the root [日志.md](日志.md); never overwrite history. Do not add separate log files under version directories.
- Follow the `AGENTS.md` inside the version you are changing. Secret handling, `.env`, and history rules remain in force for both versions.
