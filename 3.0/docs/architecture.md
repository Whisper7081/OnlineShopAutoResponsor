# 系统架构

本文概览当前代码的职责和依赖边界。企业微信 2.0 后端与桌面端企微设置页均已实现；3.0 个人微信接入本机 4.x 客户端（网页版桥接已删除）。

## 运行结构

```text
Electron renderer
    │ typed preload API / HTTP client
    ▼
Electron main process ── manages Python backend process and secrets
    │ localhost FastAPI
    ▼
service/main.py ── runtime assembly / routes / lifecycle
    ├── xianyu/       platform message and item adapter
    ├── session/      auto / paused / closed state and history
    ├── agent/        LLM response, rules, guardrails, intent/chat providers
    ├── core/         cross-layer protocols, audit and notification interfaces
    ├── qq/           implemented official QQ Bot adapter
    ├── wecom/        implemented WeCom backend adapter
    ├── wechat/       personal WeChat direction, HTTP bridge client and inbound command adapter
    ├── wechat_pc/ local WeChat 4.x client adapter (read local DB, send via UIA/OCR)
    ├── learning/     local summaries, playbook and buyer records
    └── monitor/      alerts and read-only operational analysis
```

## Message path

1. `service/xianyu/` receives an inbound message and normalizes it for the service pipeline.
2. The pipeline deduplicates and updates session history/state. A paused session is recorded without generating an automatic reply.
3. `service/agent/` builds a response using `agent/reply-rules.md`, available item/context data and the configured LLM provider. Output passes the reply guard before sending.
4. Uncertainty or configured business events can notify a human through the `core.notify.Notifier` interface; QQ、企业微信与个人微信通知器可并行组合，个人微信只向配置的发送白名单目标发送。人工接管由共享会话锁在 QQ、企业微信、个人微信之间互斥，冲突写入 `<channel>.channel.conflict` 审计。

5. 回复汇报走独立旁路 `core.notify.ReplyReporter`：闲鱼自动回复与 QQ / 企业微信 / 个人微信的人工代发成功后，把「渠道 + 对象 + 内容摘要 + 操作者」同步到 QQ 群（`qq.notify` 审计，`kind=reply_report`）。默认按 `REPLY_REPORT_WINDOW_SECONDS=60` 的窗口合并成一条消息，避免占用 QQ 群机器人主动消息额度；设为 `0` 则逐条汇报。汇报失败只静默，不影响发送主链路；未配置 QQ 时该能力自动关闭。
5. State changes and outbound actions are recorded through the audit interface. Learning and monitor modules consume local interaction/audit data for their supported functions.

## Module responsibilities

| Path | Responsibility | State |
|---|---|---|
| `desktop/` | Electron shell and React UI; accesses service through HTTP and explicit preload APIs | Implemented |
| `service/main.py` | FastAPI app, API routes, lifecycle and runtime wiring | Implemented |
| `service/xianyu/` | Mock and pyxianyu channel integration | Implemented; real account fields may need calibration |
| `service/agent/` | LLM providers, reply rules, guards, group chat and intent parsing | Implemented |
| `service/session/` | Session state machine and memory/Redis stores | Implemented |
| `service/core/` | Cross-module protocols and shared infrastructure | Implemented, including shared command parsing and dispatch |
| `service/qq/` | Official QQ Bot events, commands, WebSocket, webhook and notifications | Implemented |
| `service/wecom/` | Official WeCom intelligent-bot WebSocket adapter and group-robot webhook notifications | Implemented (P1 backend) |
| `service/wechat/` | Personal WeChat targets, HTTP bridge client, notifier and inbound command adapter | Implemented; outbound notifications and text commands |
| `wechat_pc/` | Local WeChat 4.x adapter: DB polling for inbound, UIA/OCR for outbound | Implemented; real-device verification pending |
| `service/learning/` | Local playbook, buyer records and daily summaries | Implemented |
| `service/monitor/` | Alerts, question aggregation and optional read-only dashboard capture | Implemented, with dashboard marked experimental |
| `service/wecom/` | Official WeCom intelligent-bot WebSocket adapter and group-robot webhook notifications | Implemented (P1 backend) |

## Dependency rules

- `desktop/` communicates with the backend through FastAPI; renderer UI cannot call platform APIs directly.
- Platform adapters (`xianyu/`, `qq/`, `wecom/`, `wechat/`) depend on `core/`, `session/` and configuration. They must not import `agent/`.
- Personal WeChat login state, QR image and bridge token stay in the standalone `wechat-bridge/` process or runtime environment; FastAPI only calls the localhost HTTP bridge.
- Cross-layer capabilities such as notification, chat, intent parsing and buyer context are expressed as `core/` protocols; implementations are injected at runtime.
- The pipeline depends on protocols rather than platform-specific notification implementations.
- API schemas are defined by the running FastAPI app and exposed at `/docs`; frontend shared types follow that contract.

## Local data and secrets

The desktop main process stores sensitive values with Electron `safeStorage`, then passes backend configuration through the Python process environment. The backend reads environment variables; it does not read desktop `config.json`. Learning data and item knowledge stay in local data directories excluded from version control. See [configuration and secrets](configuration.md) and [desktop development](desktop-development.md).
