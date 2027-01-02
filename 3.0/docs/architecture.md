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
    ├── wechat/       personal WeChat targets, notifier and inbound command adapter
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
| `service/wechat/` | Personal WeChat targets, notifier and inbound command adapter | Implemented; outbound notifications and text commands |
| `service/wechat_pc/` | Local WeChat 4.x adapter: DB polling for inbound, UIA/OCR for outbound | Implemented; real-device verification pending |
| `service/learning/` | Local playbook, buyer records and daily summaries | Implemented |
| `service/monitor/` | Alerts, question aggregation and optional read-only dashboard capture | Implemented, with dashboard marked experimental |

## Dependency rules

- `desktop/` communicates with the backend through FastAPI; renderer UI cannot call platform APIs directly.
- Platform adapters (`xianyu/`, `qq/`, `wecom/`, `wechat/`) depend on `core/`, `session/` and configuration. They must not import `agent/`.
- Personal WeChat login state and chat privacy stay in the user's local WeChat 4.x client (`service/wechat_pc/` + `service/wechat/`); FastAPI never stores login credentials or QR images in the repository, logs, or audit entries.
- Cross-layer capabilities such as notification, chat, intent parsing and buyer context are expressed as `core/` protocols; implementations are injected at runtime.
- The pipeline depends on protocols rather than platform-specific notification implementations.
- API schemas are defined by the running FastAPI app and exposed at `/docs`; frontend shared types follow that contract.

## Local data and secrets

The desktop main process stores sensitive values with Electron `safeStorage`, then passes backend configuration through the Python process environment. The backend reads environment variables; it does not read desktop `config.json`. Learning data and item knowledge stay in local data directories excluded from version control. See [configuration and secrets](configuration.md) and [desktop development](desktop-development.md).

## 闲鱼连接与同步

service/xianyu/live.py 托管 SDK 的注册、心跳、刷新与消息发送格式，由同一个接收循环分发 RPC 应答和实时推送。连接成功后再标记 connected；断线退避重连。商品请求及凭据刷新经受限 HTTP 会话执行，刷新结果仍只保存到系统钥匙串。

service/xianyu_sync.py 在应用层组装商品资料库、会话状态机、学习记录器与审计。历史回填直接走 SessionMachine.import_history，不进入入站 worker、Agent 或发送端口。实时消息与回填共享买家锁进行判重和写入；平台请求与模型调用在锁外。重新登录先取消旧同步、停止消费者、关闭连接并更换队列，再建立新连接和消费者。
