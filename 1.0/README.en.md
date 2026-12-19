# xianyu-custom-agent

**English** | [中文](README.md)

An Electron desktop app plus a Python backend that acts as a Xianyu customer-service agent: it replies using item and conversation context, supports human takeover, QQ group notifications and commands, anomaly alerts, daily summaries, and buyer records.

> The official QQ Bot and the Xianyu pipeline are implemented. WeCom (WeChat Work) currently has research and a plan only — no code yet. Personal WeChat and personal WeChat groups have no official bot API, so this project does not use reverse-engineered or unofficial clients.

## Current capabilities

- Automatic replies to Xianyu messages, reply guardrails, and manual pause/resume.
- Official QQ Bot: group message ingestion; `pause` / `resume` / `status` / `reply` / `note` / `copysend` / `help` commands; notifications; optional in-group Q&A.
- Electron desktop app: sign-in status, sessions, alerts, settings, item knowledge, and buyer records.
- Local learning and monitoring: daily summaries, a response playbook, buyer records, frequent-question analysis, and alerts.

See the topic docs below for platform limits, unfinished work, and risks. Planned capabilities are not configurable or usable today.

## Quick start

Backend (Python 3.11+, uv):

```bash
cd service
uv sync
cp .env.example .env  # configure the LLM as needed; never commit secrets
uv run uvicorn main:app --reload --port 8000
```

The default is `XIANYU_BACKEND=mock`, so local development works without a real Xianyu login. The QQ channel is optional; read the QQ Bot configuration guide before enabling it.

Desktop (Node.js, pnpm):

```bash
cd desktop
pnpm install
pnpm dev
```

The desktop app starts the local backend. Sensitive settings are encrypted with Electron `safeStorage`; see [`docs/desktop-development.md`](docs/desktop-development.md) for desktop development and security rules.

Windows packaging: first run `powershell -ExecutionPolicy Bypass -File service\scripts\build_backend.ps1`, then run `pnpm run package:dir` or `pnpm run package:win` from `desktop/`.

## Tests and checks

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

Run the checks relevant to your change, and report what you actually ran.

## WeCom / WeChat plan

The leading official candidate for porting the current QQ capabilities is a WeCom intelligent bot (API mode) over a WebSocket long connection. A WeCom group robot webhook can send notifications but cannot receive group messages. Group media support, external groups, and proactive-push preconditions are all limited, so QQ's in-group image operations cannot be fully replicated. Personal WeChat and personal WeChat groups are out of scope. None of this is implemented, and the planned configuration keys have no effect.

- [WeCom integration research](docs/wecom-integration-design.md)
- [WeCom implementation plan](docs/wecom-implementation-plan.md)

## Documentation

| Document | Contents |
|---|---|
| [Architecture](docs/architecture.md) | Module responsibilities, dependency direction, and message flow |
| [Desktop development](docs/desktop-development.md) | Electron process isolation, security, and development commands |
| [Configuration and secrets](docs/configuration.md) | Configuration sources, secret storage, and environment variables |
| [API contracts](docs/api-contracts.md) | Registered backend routes and contract-update rules |
| [QQ Bot](docs/qq-bot.md) | QQ platform setup, commands, event ingestion, and troubleshooting |
| [Xianyu setup](docs/xianyu-setup.md) | Xianyu channel configuration and local sign-in |
| [LLM providers](docs/llm-providers.md) | Multi-provider setup and failover |
| [Learning module](docs/learning.md) | Daily summaries, playbook, and buyer records |
| [Development plan](docs/development-plan.md) | Progress snapshot and next steps |
| [Agent rules](AGENTS.md) | Repository rules agents must follow |
| [Delivery log](../日志.md) | Changes, verification, and open items |

## Project layout

```text
agent/reply-rules.md   customer-service reply rules
service/               FastAPI backend: Xianyu, QQ, agent, sessions, learning, monitoring
desktop/               Electron + React desktop app
docs/                  architecture, development, and platform topic docs
```

This directory is the independent project root of version 1.0. The current development version is [`../2.0/`](../2.0/), and the shared delivery log is [`../日志.md`](../日志.md).

The WeCom adapter `service/wecom/` has not been created in 1.0.

## Maintenance and delivery

Changes are committed after maintainer review; pushing to the remote requires explicit maintainer approval. Append an entry to [`日志.md`](../日志.md) for every delivery. Follow [`AGENTS.md`](AGENTS.md) for pre-commit checks, log format, and branch rules.

> The topic docs and the delivery log are currently written in Chinese; this file is the English entry point only.
