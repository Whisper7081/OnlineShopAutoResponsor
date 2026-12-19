# xianyu-custom-agent

**English** | [中文](README.md)

This repository keeps the complete source of the Xianyu customer-service agent by version. The current development version is **2.0**; the previous version is archived under **1.0**. The repository root contains only the project overview, version directories, and the shared delivery log. Each version keeps its own README, AGENTS rules, and topic documentation inside its directory.

> This repository uses only official platform capabilities. Personal WeChat and personal WeChat groups have no official bot API, so reverse-engineered, hooked, or simulated clients are not used. WeCom support is limited to official intelligent bots, group robot webhooks, and related official interfaces; see the 2.0 documentation for platform limits.

## Version overview

| Version | Status | Summary |
|---|---|---|
| [2.0](2.0/README.en.md) | Current development version | Adds WeCom backend P1 on top of Xianyu auto-replies, the official QQ Bot, the desktop app, learning, and monitoring: an intelligent-bot WebSocket long connection, shared command dispatch, group-robot webhook and bot push notifications, `/api/wecom/status`, `wecom_check.py`, and offline tests. The desktop app also supports independent API keys for multiple LLM providers. |
| [1.0](1.0/README.en.md) | Archived version | Complete snapshot of the previous version, retaining Xianyu auto-replies, the official QQ Bot, the desktop app, learning, and monitoring. It does not include the 2.0 WeCom backend or the independent multi-provider API-key changes. |

Use **2.0** for development and deployment. Keep **1.0** for comparison, rollback, or reproducing older behavior. The versions are independent; do not mix their environment files, dependencies, or build artifacts.

## Project overview

The project combines an Electron desktop app with a Python/FastAPI backend for Xianyu customer service: it reads buyer messages, generates replies from item and conversation context, and supports reply guardrails, human takeover, QQ group commands, anomaly alerts, daily summaries, response learning, and buyer records.

### Current 2.0 capabilities

- Automatic Xianyu replies, reply guardrails, manual pause/resume, and session state handling.
- Official QQ Bot: WebSocket/webhook ingestion, `pause` / `resume` / `status` / `reply` / `note` / `copysend` / `help` commands, natural-language proposals, in-group Q&A, and notifications.
- WeCom backend P1: intelligent-bot API-mode WebSocket connection; @ messages in the configured internal group enter the shared command dispatcher; group-robot webhook notifications and intelligent-bot push; status API and self-check script.
- Electron desktop app: sign-in status, sessions, alerts, settings, item knowledge, learning, and buyer records; independent API-key injection for multiple LLM providers.
- Local learning and monitoring: daily summaries, a response playbook, buyer records, anomaly detection, bargaining frequency, and frequent-question aggregation.

WeCom in 2.0 covers the P1 backend only. The desktop WeCom settings page, group media forwarding, URL callback mode, and WeChat one-to-one channels are not implemented. External groups and personal WeChat groups are outside the officially supported scope.

## Repository layout

```text
.
├── README.md                repository overview (Chinese)
├── README.en.md             repository overview (English)
├── 日志.md                  shared delivery log for the whole repository (append only)
├── .gitignore               ignore rules for root-level local artifacts
├── 1.0/                     complete previous version
│   ├── README.md / README.en.md
│   ├── AGENTS.md
│   ├── agent/ desktop/ docs/ scripts/ service/
│   └── .gitignore
└── 2.0/                     complete current development version
    ├── README.md / README.en.md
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
uv run uvicorn main:app --reload --port 8000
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

Install and start the desktop app from `1.0/desktop`. WeCom in 1.0 has research and planning documents only; no WeCom backend is implemented.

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

- [2.0 README](2.0/README.en.md) ([中文](2.0/README.md)) and [2.0 AGENTS](2.0/AGENTS.md)
- [2.0 architecture](2.0/docs/architecture.md), [configuration and secrets](2.0/docs/configuration.md), and [API contracts](2.0/docs/api-contracts.md)
- [2.0 WeCom research](2.0/docs/wecom-integration-design.md) and [implementation plan](2.0/docs/wecom-implementation-plan.md)
- [1.0 README](1.0/README.en.md) ([中文](1.0/README.md)) and [1.0 AGENTS](1.0/AGENTS.md)
- [Shared delivery log](日志.md)

## Version maintenance

- `2.0/` is the current development version; `1.0/` is archived for comparison and rollback. Changes to `1.0/` require explicit maintainer approval.
- Keep each version's README, AGENTS, topic docs, and runtime configuration inside its own directory. Do not copy one version's configuration or build artifacts into the other.
- Append every delivery, fix, or repository migration to the root [日志.md](日志.md); never overwrite history. Do not add separate log files under version directories.
- Follow the `AGENTS.md` inside the version you are changing. Secret handling, `.env`, and history rules remain in force for both versions.
