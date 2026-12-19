# xianyu-custom-agent

**English** | [中文](README.md)

An Electron desktop app plus a Python backend that acts as a Xianyu customer-service agent: it replies using item and conversation context, supports human takeover, QQ group notifications and commands, a WeCom backend, anomaly alerts, daily summaries, and buyer records.

> This project uses only official platform capabilities. Personal WeChat and personal WeChat groups have no official bot API, so reverse-engineered or unofficial clients are not used. For implemented, pending, and unimplemented capabilities and platform limits in 2.0, see [`PROCESS.md`](PROCESS.md).

## Quick start

Backend (Python 3.11+, uv):

```bash
cd service
uv sync
cp .env.example .env  # configure as needed; never commit secrets
uv run uvicorn main:app --reload --port 10086
```

The default is `XIANYU_BACKEND=mock`, so local development works without a real Xianyu login. QQ and WeCom are optional; read their configuration docs before enabling them.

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

## WeCom configuration

The WeCom backend uses an official intelligent bot in API mode over a WebSocket long connection. Set `WECOM_BOT_ID`, `WECOM_BOT_SECRET`, and `WECOM_TARGET_CHAT_ID` to enable it. Group messages are accepted only from the target internal group and pass through `WECOM_ADMIN_USER_IDS` into the shared `core` command dispatcher; duplicate `msgid` values are dropped.

With only `WECOM_WEBHOOK_URL` configured, only alerts/escalations/customization notices are enabled. When both are configured, `WECOM_NOTIFY_TRANSPORT` selects webhook, bot push, or automatic selection. Check status through `GET /api/wecom/status`; the self-check script is `service/scripts/wecom_check.py`.

See the platform limits, progress, and verification checklist:

- [Development progress PROCESS.md](PROCESS.md)
- [WeCom integration research](docs/wecom-integration-design.md)
- [WeCom implementation plan](docs/wecom-implementation-plan.md)

## Documentation

| Document | Contents |
|---|---|
| [Development progress](PROCESS.md) | Implemented, pending, and unimplemented capabilities in 2.0 |
| [Architecture](docs/architecture.md) | Module responsibilities, dependency direction, and message flow |
| [Desktop development](docs/desktop-development.md) | Electron process isolation, security, and development commands |
| [Configuration and secrets](docs/configuration.md) | Configuration sources, secret storage, and environment variables |
| [API contracts](docs/api-contracts.md) | Registered backend routes and contract-update rules |
| [QQ Bot](docs/qq-bot.md) | QQ platform setup, commands, event ingestion, and troubleshooting |
| [WeCom research](docs/wecom-integration-design.md) | Platform limits, protocol, and constraints |
| [WeCom implementation plan](docs/wecom-implementation-plan.md) | Completed and pending work |
| [Xianyu setup](docs/xianyu-setup.md) | Xianyu channel configuration and local sign-in |
| [LLM providers](docs/llm-providers.md) | Multi-provider setup and failover |
| [Learning module](docs/learning.md) | Daily summaries, playbook, and buyer records |
| [Development plan](docs/development-plan.md) | Progress snapshot and next steps |
| [Agent rules](AGENTS.md) | Version-local repository rules |
| [Delivery log](../日志.md) | Shared changes, verification, and open items |

## Project layout

This directory is the independent project root of version 2.0:

```text
agent/reply-rules.md   customer-service reply rules
service/               FastAPI backend: Xianyu, QQ, WeCom, agent, sessions, learning, monitoring
desktop/               Electron + React desktop app
docs/                  architecture, development, and platform topic docs
PROCESS.md             2.0 development progress
```

The shared delivery log is at [`../日志.md`](../日志.md); version 1.0 is archived at [`../1.0/`](../1.0/).

## Maintenance and delivery

Changes are committed after maintainer review; pushing to the remote requires explicit maintainer approval. Append an entry to the shared [`../日志.md`](../日志.md) for every delivery. Follow this directory's [`AGENTS.md`](AGENTS.md) and the root overview for pre-commit checks, log format, and repository rules.
