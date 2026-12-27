# Xianyu Customer Service Assistant

[中文](README.md) | **English**

A local-first AI customer-service workspace for Xianyu sellers: **Electron desktop app + FastAPI backend + controlled Agent**. It brings message access, automatic replies, human takeover, guardrails and audit, learning and operations, and multi-model Agent capabilities into one desktop application.

> **Version note**: Use **`3.0/`** for normal daily use and primary maintenance. **`4.0/`** is a dedicated version created by the developer for a **Hackathon competition** (copied from `3.0/` with personal WeChat removed, retaining Xianyu, QQ, and WeCom). `1.0/` and `2.0/` are read-only snapshots; do not edit them.

## Project introduction

### What problem it solves

Xianyu sellers answer the same questions all day: product specs, stock, discounts, shipping, and how to order a custom item. Messages are easy to miss during peak hours or at night. At the same time, price changes, after-sales issues, responsibility decisions, and questions without reliable evidence must not be answered carelessly by a model.

This project turns that workflow into a configurable, pausable, auditable local workspace:

- **Automatic replies for standard questions**: the model replies using the reply rules, product knowledge, and buyer context, and every outbound reply passes through the output guard.
- **Complex or risky conversations go to a human**: custom orders, bargaining, after-sales, emotional buyers, missing information, or tool errors trigger a pause or alert for manual takeover.
- **Multi-channel coordination**: Xianyu is the primary channel, with official QQ Bot, WeCom, and local WeChat 4.x support for takeover alerts, status changes, and human-reply reports.
- **Improves over time**: customer profiles, daily summaries, a playbook, and frequent-question gaps help you review and reuse good human replies.
- **Local control of data and secrets**: the desktop main process manages configuration, sensitive credentials are encrypted with the OS secure storage, and the renderer never sees plaintext secrets.

### Who it is for

- Xianyu sellers with a high volume of repetitive inquiries who want standard questions handled automatically;
- Small custom-order teams that need human takeover, multi-channel notifications, and an audit trail;
- Users who want configuration, secrets, and data kept on their own machine while choosing their own model provider;
- Developers extending the existing channel adapters, guardrails, MCP / Persona / RAG capabilities.

### How it works

```text
Buyer message
  → Channel adapter (Xianyu / QQ / WeCom / personal WeChat)
  → Unified pipeline (deduplication, rate limit, session-state check)
  → Rule base + product knowledge + buyer context (optional Persona / RAG)
  → LLM generation (controlled calls to allowlisted tools)
  → Guardrail check
  → Auto reply / pause session / human-takeover notification
  → Audit, Trace, daily summary and playbook learning
```

This is **not a fully unattended bot**. Safety comes first: `paused` sessions never auto-reply, every outbound reply passes through the guard, write and collaboration tools are audited, and the model may not invent product, order, shipping, or price information.

### Design principles

- **Local first**: the desktop app bundles and manages the backend; configuration, runtime data, and secrets stay on the machine, and you choose the model service.
- **Human in the loop**: risky, uncertain, tool-failed, or decision-heavy conversations are handed to a person.
- **Safe and auditable**: rule base, output guard, channel allowlists, shared session locks, end-to-end audit, and Trace.
- **Extensible**: unified channel adapters, multi-provider model routing, controlled Tool Calling, MCP tools, Persona profiles, hybrid RAG, plugin hooks, and scheduled jobs.

## Download

- Releases: [GitHub Releases](https://github.com/Whisper7081/OnlineShopAutoResponsor/releases)
- Current installer: [Xianyu Customer Service Assistant 3.0 · Windows x64 desktop installer · Preview 3](https://github.com/Whisper7081/OnlineShopAutoResponsor/releases/tag/astrbot-windows-3.0-preview.3)
- File: `xianyu-custom-agent-setup-0.1.0-x64.exe` (about 138 MB)
- Platform: Windows 10 / 11 x64

SHA-256:

```text
21cfde18e4a6e16229199858ce8db382c72fddfce2c9a05bf1a57e3076fe33e5
```

> The installer is currently unsigned, so Windows SmartScreen may show “Unknown publisher”. Verify the SHA-256 above before choosing to run it. The package bundles the Python backend, reply rules, and the desktop UI; no separate Python or Node.js installation is required.

## Core capabilities

| Area | What it provides |
|---|---|
| **Multi-channel access** | Xianyu (`mock` local simulator / `pyxianyu` real channel), official QQ Bot (WebSocket / Webhook), WeCom (official intelligent bot / group webhook / URL callback), and local WeChat 4.x on Windows (database polling + UIA/OCR + risk controls) |
| **Customer-service pipeline** | Session state machine (`auto` / `paused` / `closed`), deduplication and rate limiting, custom-order scripts, automatic replies, human takeover, shared session locks, cross-channel notifications |
| **Safety and guardrails** | Rule base in `agent/reply-rules.md`, output guard `agent/guard.py`, allowlists and authorization, end-to-end audit; paused sessions never auto-reply |
| **Agent workbench** | Multiple LLM providers, role-based routing and failover, controlled Tool Calling (allowlisted tools + step limits), MCP tools, Persona profiles, hybrid RAG, plugin hooks, UMO scheduler, Trace debugging |
| **Desktop pages** | Operations overview, Agent workbench, session monitor, alerts and takeover, profiles and summaries, login state, products and rules, audit log, system settings |
| **Authentication and local security** | Admin password on launch; 3 attempts with 5 / 10 / 15 minute progressive lockouts; trusted-device remember-login; recovery question and answer; secrets stored via `safeStorage` / OS keychain and never echoed or written to plaintext config |
| **Operations and learning** | Customer profiles, daily summaries, playbook, frequent-question gaps, hot products, reply trends and channel health; P3 dashboard scraping is experimental and read-only |

### Boundaries

- Local WeChat support relies on the installed WeChat 4.x desktop client and only works with allowlisted chats. Real-device messaging, OCR/UIA stability, and risk controls still need validation in a real environment.
- Real Xianyu access relies on the community `pyxianyu` package, whose endpoints may change. The default `mock` channel works without a real account for local development and tests.
- The project never fabricates product, order, shipping, or sales data. Data comes from local records, real APIs, or configuration; scraped data is labeled as such.
- The preview installer is unsigned. Code signing must be configured before a production distribution.

## User guide

The steps below go from first launch to daily use. All pages are in the left navigation bar. When unsure about an option, keep the default or change only the fields marked as required or recommended.

### 1. Install and launch

1. Download `xianyu-custom-agent-setup-0.1.0-x64.exe` from [Releases](https://github.com/Whisper7081/OnlineShopAutoResponsor/releases).
2. Double-click the installer, choose an installation directory, and finish the wizard. Shortcuts named “闲鱼客服助手” are created on the desktop and in the Start menu.
3. If Windows SmartScreen shows “Unknown publisher”, verify the SHA-256 above and then choose “Run anyway”. This is expected because the preview installer is not code-signed.
4. Launch from the shortcut. The app starts the bundled local backend automatically; the bottom-left corner shows its status. On first launch the bundled reply rules are copied to the user data directory.
5. The installer already contains the Python backend and rules. Normal use does **not** require installing Python, Node.js, or starting services from a terminal.

### 2. First launch: set the admin password

The first screen is an identity-verification page rather than the main UI:

1. Set an **admin password** (at least 6 characters) and confirm it.
2. Enter your own **password-recovery question** (at least 2 characters, e.g. “What was the name of my first pet?”) and **recovery answer** (at least 2 characters, confirmed once). You can choose any question; the answer is case-insensitive and surrounding whitespace is ignored.
3. Click “保存密码并进入” (Save password and continue). The password and recovery answer are stored only as irreversible hashes in the local OS secure storage; they are never uploaded or written to config files or logs.
4. Verification then remains valid **for the rest of this run**: switching pages, opening system settings, or moving focus away from the window does not ask again. Click “立即锁定” (Lock now) in the settings header, or quit and reopen the app, to require verification again.

**Forgot password and lockouts**

- The sign-in page has a “忘记密码？” (Forgot password?) link: answer the recovery question you set on first launch, then choose a new admin password. Wrong answers also count toward the attempt limit.
- Three consecutive failures trigger a lockout: **5 minutes** the first time, **10 minutes** the second time, and **15 minutes** for the third and later times. A countdown is shown, and restarting the app does not bypass the lockout.
- If an older installation had a password but no recovery question, sign in with the original password and set one under **System Settings → Security**. Without a recovery question, the sign-in page explains this and disables the reset button; it never bypasses password verification.

**Trusted devices**

- Tick “Remember this device” on the sign-in page. After successful verification, a marker is stored in local secure storage; the next launch signs in automatically without asking for the password.
- You can enable or disable this under **System Settings → Security**. Changing the admin password or resetting it via the recovery question invalidates auto-login and requires verification again.
- Do not enable remember-login on a shared computer. Use “立即锁定” (Lock now) before leaving.

### 3. Configure an LLM

1. Open **System Settings → LLM Configuration**.
2. For a single provider, fill in:
   - `LLM Base URL`: an OpenAI-compatible endpoint, such as the `/v1` URL documented by your provider;
   - `LLM Model`: the model name;
   - `LLM API Key`: paste the key. Saved values are never shown; once the status says “Configured”, leaving the field blank keeps the existing key.
3. For multiple providers, declare each provider in the “Multi-provider configuration JSON array” with `name`, `base_url`, `model`, `api_key_env`, optional `roles`, and `priority`, then enter an API key for each `api_key_env`. Note that `api_key_env` is a variable name (such as `DEEPSEEK_API_KEY`), **not** the `sk-...` key itself; new providers get a suggested `PROVIDER_N_API_KEY` name automatically, and the actual `sk-...` key goes into the separate “Independent API Key” password box below the card. Keys are encrypted separately; leaving one blank does not overwrite an existing key. After filling in the API URL and API key, click “获取模型” (Fetch models) next to the model field to choose from the provider's `/models` list and fill the model automatically. If the service does not support that endpoint, you can still enter the model name manually.
4. Click “保存配置” (Save) or “保存并重启后端” (Save and restart backend) and confirm. **A backend restart is required for new model settings to take effect.**
5. Open **Agent Workbench → Model Switching & Runtime** to see the active provider, roles, failure count, and latest error; click “测试连接” (Test connection) or “切换” (Switch) to change the runtime provider temporarily (this does not overwrite saved config and is audited). If roles such as `chat_fast`, `chat_agent`, or `vision` are configured, requests are routed by role; a provider without a role acts as the general fallback.

See [Multi-provider LLM configuration](3.0/docs/llm-providers.md) for all fields and examples.

### 4. Connect a real Xianyu account

The default channel is `mock` (local simulator), useful for learning the UI and workflow. It does **not** connect to real Xianyu or receive real buyer messages.

To connect a real account:

1. Open **Login State** in the left navigation.
2. Recommended: click “打开闲鱼扫码登录（自动抓取）” (Open Xianyu QR login and capture automatically). Scan and confirm with the mobile Xianyu app in the separate window. The main process extracts cookies and sends them to the local backend for online validation; only after validation passes are they written to the Windows keychain. The UI shows only a masked account and login status.
3. Alternatively use “手动粘贴浏览器 Cookie（备用方式）” (paste a browser cookie manually). Follow the steps on the page to copy the complete cookie; submission requires confirmation, replaces the old login only after validation, and the input is cleared immediately.
4. Go to **System Settings → Universal Access**, find the “Xianyu backend mode” field, click the `select` button, choose `pyxianyu · Real channel`, then click “重启后端” (Restart backend) or use “保存并重启后端”.
5. The real channel depends on `pyxianyu` (bundled in the installer; for source runs use `uv sync --extra xianyu`). If the login expires or validation fails, return to Login State and sign in again. Clicking “主动登出” (Log out) deletes the cookie from the local keychain and disconnects the real channel; it does not affect the Xianyu account itself.

> Use only accounts you are authorized to use and follow platform rules. `pyxianyu` is a community project; platform API changes may require dependency updates.

### 5. Configure product knowledge and reply rules

Open **Products & Rules**:

- **Customer-service reply rules**: shows the rules file, load status, and version history. The rules file is the base of every model reply. By default it lives at `agent/reply-rules.md` inside the user data directory (or `3.0/agent/reply-rules.md` when developing from source). After editing it, click “重新加载” (Reload) on the page and confirm to hot-reload.
- **Xianyu product knowledge board**: products fetched from Xianyu appear on the left. Select a product to add notes, aliases/recognition keywords (to avoid mixing up similar items), product images, and image-send instructions. After saving, the Agent uses these materials the next time it recognizes the item, and sends matching images through the image-sending port.
- **Quick product lookup**: enter a Xianyu item ID to read the product details returned by the channel. If unavailable, the UI says so instead of inventing attributes.
- **Frequent questions and rule gaps**: aggregates questions from local interaction history and compares coverage in reply rules and product knowledge to suggest topics to add.
- **Yuxiaopu dashboard (P3)**: experimental read-only scraping, disabled by default. Values are scraped, not official Xianyu API data, and never drive automatic decisions.

### 6. Daily customer-service workflow

| Page | What you can do |
|---|---|
| **Operations Overview** | View session/reply trends (7 / 14 / 30 days), QQ / WeCom / personal WeChat channel health, hot products, frequent-question gaps, playbook TOP 5, and alerts. Data comes from local records and backend aggregation; no business data is fabricated |
| **Session Monitor** | Refreshes every 5 seconds; search by buyer name / ID / product / message; open a buyer to view chat history and product clues; manually **pause** or **resume** automatic replies. A paused session never auto-replies until a human resumes it |
| **Alerts & Takeover** | View custom orders, sessions requiring human takeover, and system alerts; filter by alert type; after handling, return to Session Monitor to resume auto-reply |
| **Profiles & Summaries** | Three tabs: **Customer Profiles** (chats, products, orders, images, manually mark as received; deleting a profile requires confirmation), **Daily Summaries** (view by date or generate one now), **Playbook** (reusable replies learned from human replies and summaries) |
| **Login State** | View Xianyu channel and cookie status, masked account, save time; QR login, manual cookie submission, log out |
| **Products & Rules** | Reply-rule hot reload, product knowledge board, product lookup, frequent-question gaps, P3 dashboard scraping |
| **Audit Log** | Filter by event name or buyer to trace pauses/resumes, notifications, guard blocks, and other write or processing actions |
| **Agent Workbench** | **Model Switching & Runtime**: test model connectivity and switch providers temporarily; **Extension Control**: start/stop adapters, MCP tools, Persona, plugins, and scheduled jobs; **Debug Sandbox & Trace**: send simulated messages over the mock channel and inspect the tool trace, guard blocks, and escalation reasons |
| **System Settings** | LLM configuration, Agent & extensions (Tool Calling, Embedding, MCP, Persona), QQ Bot, WeCom Bot, personal WeChat, Universal Access, General, Security |

A suggested daily routine: check Operations Overview, handle sessions in Session Monitor and Alerts & Takeover, review Daily Summaries and Playbook, then verify key actions in Audit Log.

### 7. Optional channels

Xianyu is the primary channel; QQ, WeCom, and personal WeChat can be enabled as needed. An unconfigured channel does not affect the mock Xianyu channel. All channel settings are under System Settings and require a backend restart to take effect.

- **Official QQ Bot**: configure AppID, AppSecret, target group OpenID, admin IDs, etc. under **System Settings → QQ Bot Configuration**. Supports WebSocket or Webhook access, group commands, and notifications. See [QQ Bot documentation](3.0/docs/qq-bot.md).
- **WeCom**: configure an intelligent bot's BotID / Secret / target group chatid, or a group webhook / URL callback under **System Settings → WeCom Bot Configuration**. Only official WeCom capabilities are supported, not external groups or personal WeChat. See [WeCom integration design](3.0/docs/wecom-integration-design.md).
- **Personal WeChat (local 4.x client)**: configure send allowlists (`room:<group>` / `contact:<contact>`) and command admin sender IDs under **System Settings → Personal WeChat Configuration**. The local WeChat 4.x client must be signed in in the same Windows session as the desktop app; only allowlisted chats are used, with rate limiting and risk controls. Real-device stability still needs validation. See [Personal WeChat integration](3.0/docs/wechat-pc-integration-design.md) and [risk controls](3.0/docs/wechat-pc-risk-control.md).

### 8. Universal Access settings

**System Settings → Universal Access** renders fields from the backend's `/api/adapters/schemas` metadata:

- A **`select` field** is a button (for example “Xianyu backend mode”). Clicking opens a quick list of modes; selecting one saves it immediately.
- A **`string` field** is a button. Clicking expands an inline input; fill it in and save. Secret fields show only “Configured / Not set”, never echo the value, and clear the input after saving.
- Some saved fields require clicking “重启后端” (Restart backend) at the top of the panel to take effect; the page refreshes current values after saving.
- Unregistered fields and types other than `select` / `string` remain read-only. Secrets are still managed by Electron `safeStorage` or the Windows keychain.

### 9. Data, backup, and reset

- Configuration, secrets, a copy of the rules, and runtime data are stored in the app's user data directory, normally `%APPDATA%\xianyu-custom-agent-desktop` on Windows:
  - `config.json`: non-sensitive configuration;
  - `secrets.bin`: encrypted secrets and admin password hashes managed by `safeStorage`;
  - `agent/reply-rules.md`: copy of the reply rules;
  - `data/`: audit log `audit.jsonl`, Trace `traces.jsonl`, learning data and product knowledge, etc.;
  - `logs/backend.log`: backend log.
- **Backup**: quit the app first, then copy the whole user data directory. `secrets.bin` is encrypted by the current Windows user's `safeStorage`; after moving to another computer or reinstalling Windows it may not decrypt, so API keys and other secrets must be entered again.
- **Reset**: uninstalling normally does not remove the user data directory. To fully reset, back it up first, quit the app, and delete that directory. Make sure any customer data, rules, and audit records you need are saved first.

### 10. FAQ

**The app does not start, or the log says `Lock file can not be created`?**
Check whether the program directory carries a Windows `Low Mandatory Level` integrity label. In PowerShell run:

```powershell
icacls "<program or repository directory>" /setintegritylevel M /T
```

Then start the app again. For a source build whose `3.0\desktop\release` directory has the label, run the same command on the repository root before rebuilding.

**The UI says “Backend error / Backend not ready”?**
Check the service status at the bottom of the app or `logs/backend.log`, and click “Restart backend” in the prompt to retry. Make sure port 10086 is not used by another program, or stop an old backend process and restart the app.

**Model calls fail or are slow?**
Check the Base URL, model name, and API key under **System Settings → LLM Configuration**, save, and make sure the backend was restarted. Open **Agent Workbench → Model Switching & Runtime** and click “Test connection” to see the error. With multiple providers, check the corresponding `api_key_env` and role routing.

**Saved configuration has no effect?**
Most backend settings take effect only after restarting the local backend. Use “Save and restart backend” in System Settings or “Restart backend” in Universal Access.

**Real Xianyu messages are not getting automatic replies?**
Check, in order: Login State shows a configured, validated cookie; Universal Access shows `pyxianyu` and the backend was restarted; the session is not `paused`; Audit Log or the backend log shows no guard block, escalation, or platform API error. `mock` mode never connects to a real account.

**Forgot the admin password and did not set a recovery question?**
The app never bypasses verification. Sign in with the original password and set a recovery question and answer under **System Settings → Security**. If you later forget it, use “Forgot password?” to reset by answering the question.

**Windows says the publisher is unknown?**
The preview installer is not code-signed, so SmartScreen may warn. Verify the SHA-256 on the Release page before choosing to run it. Configure code signing before a production distribution.

## Quick start (from source)

Prerequisites: **Python 3.11+ / uv** and **Node.js 20+ / pnpm**.

**Backend**

```bash
cd 3.0/service
uv sync
cp .env.example .env   # configure as needed; never commit .env or real secrets
uv run uvicorn main:app --reload --port 10086
```

The default is `XIANYU_BACKEND=mock`. For the real Xianyu channel or P3 dashboard scraping, install the optional extras:

```bash
uv sync --extra xianyu --extra dashboard
```

Local API docs: <http://127.0.0.1:10086/docs>

**Desktop**

```bash
cd 3.0/desktop
pnpm install
pnpm dev
```

The desktop main process manages `safeStorage`, configuration, and the Python backend process. The renderer never touches the filesystem, environment variables, or raw secrets. In development, the desktop app starts the backend and stores configuration in the per-user application data directory.

## Checks

```bash
cd 3.0/service
uv run ruff check .
uv run mypy .
uv run pytest -q
```

```bash
cd 3.0/desktop
pnpm lint
pnpm tsc --noEmit
pnpm test
pnpm build
```

Tests are mostly offline unit tests and do not need real platform credentials. Changes that touch Xianyu, WeChat, or WeCom still require manual verification against the relevant real environment.

## Build the Windows installer

Rebuild the Python backend first, then package the Electron app:

```powershell
cd 3.0\service
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\build_backend.ps1

cd ..\desktop
pnpm package:win
```

Outputs:

```text
3.0\service\dist\backend\backend.exe
3.0\desktop\release\xianyu-custom-agent-setup-0.1.0-x64.exe
```

Notes:

- If PowerShell blocks `build_backend.ps1` because it is unsigned, the `-ExecutionPolicy Bypass` flag above applies only to that process and does not change the system policy.
- If packaging output inherits a Windows `Low Mandatory Level` label, run `icacls "<repository root>" /setintegritylevel M` in the repository root before rebuilding.
- `pnpm package:win` runs `electron-vite build` and then uses `electron-builder` to produce the NSIS installer and the unpacked directory `release\win-unpacked\`.

## Repository layout

```text
.
├── README.md / README.en.md   repository overview (Chinese / English)
├── AGENTS.md                  root development and collaboration rules
├── PROCESS.md                 development progress overview
├── 日志.md                    shared delivery log (append-only)
├── 1.0/                       read-only historical snapshot
├── 2.0/                       read-only baseline snapshot
├── 3.0/                       normal daily-use version (primary workspace)
│   ├── AGENTS.md              security rules and architecture constraints
│   ├── PROCESS.md             implemented items and pending verification
│   ├── KNOWLEDGE.md           domain rules, glossary, and business decisions
│   ├── TECH.md                architecture and AstrBot evolution specification
│   ├── agent/                 reply rule base (reply-rules.md)
│   ├── desktop/               Electron + React + TypeScript desktop app
│   │   └── src/{main,preload,renderer,shared}/
│   ├── service/               Python / FastAPI backend
│   │   ├── agent/             LLM, guardrails, Tool Calling, RAG, Persona, MCP
│   │   ├── core/              UMO, AdapterManager, UnifiedPipeline, plugins, scheduler
│   │   ├── xianyu/ qq/ wecom/ wechat/ wechat_pc/   channel adapters
│   │   ├── session/ learning/ monitor/              sessions, learning, monitoring
│   │   └── tests/             offline unit tests
│   └── docs/                  architecture, API, configuration, channels, desktop
└── 4.0/                       developer Hackathon edition (personal WeChat removed; Xianyu / QQ / WeCom only)
```

## Documentation

| Topic | Documents |
|---|---|
| Rules and security | [AGENTS.md](AGENTS.md) · [3.0/AGENTS.md](3.0/AGENTS.md) · [SECURITY.md](SECURITY.md) |
| Progress and delivery history | [PROCESS.md](PROCESS.md) · [3.0/PROCESS.md](3.0/PROCESS.md) · [日志.md](日志.md) |
| 3.0 entry point and domain knowledge | [3.0/README.md](3.0/README.md) · [3.0/KNOWLEDGE.md](3.0/KNOWLEDGE.md) · [3.0/TECH.md](3.0/TECH.md) |
| 4.0 (Hackathon edition) | [4.0/README.md](4.0/README.md) · [4.0/AGENTS.md](4.0/AGENTS.md) |
| Architecture and API | [Architecture](3.0/docs/architecture.md) · [API contracts](3.0/docs/api-contracts.md) |
| Configuration and desktop security | [Configuration and secrets](3.0/docs/configuration.md) · [Desktop development](3.0/docs/desktop-development.md) |
| Models and Agent | [Multi-provider LLM](3.0/docs/llm-providers.md) · [AstrBot specification](3.0/TECH.md) |
| Channels | [Xianyu setup](3.0/docs/xianyu-setup.md) · [QQ Bot](3.0/docs/qq-bot.md) · [WeCom](3.0/docs/wecom-integration-design.md) · [Personal WeChat](3.0/docs/wechat-pc-integration-design.md) · [WeChat risk controls](3.0/docs/wechat-pc-risk-control.md) |
| Older versions | [2.0 README](2.0/README.md) · [1.0 README](1.0/README.md) |
| License and conduct | [LICENSE](LICENSE) · [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) |

## Maintenance rules

- All new development belongs in `3.0/`; `1.0/` and `2.0/` are read-only and must not share dependencies, environment files, or build artifacts with it.
- Never commit credentials, cookies, AppSecret values, API keys, webhook URLs, QR codes, or personal information to code, logs, audit records, or plaintext configuration. Do not modify `.env`.
- Append every delivery to the root [日志.md](日志.md) with the actual changes, validation results, remaining issues, and commit status.
- Do not add or remove dependencies, change build configuration, or run `git commit` / `push` / Issue / PR operations without explicit maintainer authorization.
