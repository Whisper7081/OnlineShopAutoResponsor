# 企业微信 / 微信 Bot 接入 — 实施任务清单

> 配套文档：[`wecom-integration-design.md`](wecom-integration-design.md)（技术调研与方案依据）。
> 当前状态：**P1 后端与桌面端设置页已实现，P2 媒体与 URL 回调已实现**（`service/wecom/`、`service/core/channel.py`、共享指令派发、配置、状态接口、自检脚本、`WecomSettingsForm`）；剩余为真实企业群联调、群内图片 `copysend` 平台限制验证以及 P3 微信 1 对 1 通道（可选）。
> 注：2026-12-19 起 3.0 另按维护者授权新增个人微信号/个人微信群接入，见 [`wechat-personal.md`](wechat-personal.md)；本文以下“不做个人微信”仅指本企业微信实施清单的范围。
> 本文回答三个问题：**要补什么、每块写在哪个文件/文件夹、怎么验收**。
> 规则：未实现的能力在 README / AGENTS / 桌面端一律标注「规划 / 待实现」，不得写成已可用；新增依赖、改 QQ 封装、改 `.env.example`、改 README/AGENTS、改桌面端主进程均按 [`AGENTS.md`](../AGENTS.md) 的变更与验证规则先取得确认。

---

## 0. 范围与结论

| 目标 | 结论 | 阶段 |
|---|---|---|
| 在企业微信内部群复刻 QQ 群指令（pause/resume/status/reply/note/copysend/help）、自然语言指令、群答疑 | 用**智能机器人 WebSocket 长连接**实现 | P1 |
| 定制 / 捞人 / 告警通知 | 企业微信**群机器人 webhook**（只发不收）+ 智能机器人主动推送（需先交互） | P1 |
| 群内图片 `copysend`、图片通知、单聊图片/文件 | 群聊入站图片官方仅支持单聊；图片转发放 P2 | P2 |
| URL 回调模式（公网、加密、验签） | 需要公网；P2 | P2 |
| 微信公众号 / 微信客服 / 小程序客服 | 都是 1 对 1 会话，不是群；需要公网回调；独立适配层 | P3（可选） |
| 个人微信 / 个人微信群 | 无官方 Bot API；不做逆向/外挂 | **不做** |

**P0 交付物**（已完成）：

- [x] 新分支 `feat/wecom-wechat-bot`
- [x] `docs/wecom-integration-design.md`：调研结论、通道矩阵、协议、限制、技术栈、配置/接口/审计草案、风险与来源
- [x] `docs/wecom-implementation-plan.md`：本文件
- [x] `README.md`：增加企业微信规划状态与文档索引，不改动现有 QQ/闲鱼能力描述
- [x] `AGENTS.md`：登记企微规划边界与文档入口
- [x] `日志.md`：追加调研与文档记录（模型、范围、验证、遗留、提交状态）

> 本次不改业务代码、不加依赖、不创建 `service/wecom/` 占位空文件（避免被误认为已实现）。

---

## 1. 实施原则（写代码前先看）

1. **官方 API only**：只用企业微信智能机器人、群机器人 webhook、后续公众号/微信客服；不做个人微信逆向。
2. **不复制 776 行派发器**：把 `service/qq/` 中与平台无关的指令解析、白名单、去重、自然语言、群答疑抽到 `service/core/`，QQ 和企微通过 `ChannelProfile` 参数化。
3. **QQ 行为零回归**：现有审计事件名（`qq.command`、`qq.command.denied`、`qq.nl.*`、`qq.chat`）、暂停原因（`qq_command` 等）、接口与测试保持不变；`qq/commands.py`、`qq/dispatcher.py` 保留兼容导出。
4. **适配层隔离**：`service/wecom/` 不得 import `service/agent/`；通知/答疑/意图/上下文继续走 `service/core/` 协议 + 依赖注入。
5. **配置只走环境变量**：后端只读环境变量；密钥（`WECOM_BOT_SECRET`、`WECOM_WEBHOOK_URL`）在桌面端用 `safeStorage` 加密，后端不读 `config.json`。
6. **审计可区分通道**：QQ 保留 `qq.*`，企微用 `wecom.*`；状态机暂停原因用 `wecom_command` / `wecom_human_reply` / `wecom_human_note` / `wecom_human_copy`，与 QQ 并存。
7. **测试离线优先**：沿用 QQ 的假网关/假客户端模式，真实企业账号只做最后联调。
8. **能力边界写进文档**：群聊只收文本/图文混排、外部群不支持、主动推送需先交互、连接唯一性、24h 窗口与限频，必须在 README / 桌面端提示 / `docs/wecom-bot.md` 中明示。

---

## 2. 文件级任务清单（P1）

> 图例：**新增** / **修改** / **不改**；「验收」指该文件完成的判据。

### 2.1 `service/core/` — 通道无关协议与共享逻辑

| 文件 | 动作 | 写什么 | 验收 |
|---|---|---|---|
| `service/core/channel.py` | **新增** | `ChannelAttachment`、`ChannelEvent`、`ChannelProfile`、`ChannelAdapter` 协议（`name`、`admin_ids`、`allow_all_members`、`audit_prefix`、`actor_prefix`、`pause_reason_prefix`、`display_name`）；事件字段对齐 QQ 现有 `QQCommandEvent`（`event_id`、`sender_id`、`conversation_id`、`text`、`attachments`、`reply_token`） | 只依赖标准库/dataclass；被 `core` 与 `wecom` 导入不产生循环；有单测覆盖 profile 默认值 |
| `service/core/commands.py` | **新增** | 从 `service/qq/commands.py` 迁出 `CommandKind`、`Command`、`USAGE_TEXT`、`parse_command`、`@` 前缀/全角斜杠/大小写容错、昵称解析与 `buyer_id` 校验；可保留 `qq/commands.py` 的 re-export | 与现有 `test_qq_commands.py` 行为逐条一致；QQ 旧导入路径仍可用 |
| `service/core/dispatcher.py` | **新增** | 从 `service/qq/dispatcher.py` 迁出 `CommandDispatcher`、`CommandOutcome`、`HumanReplySender`、`HumanReplyError`、`BuyerResolutionError`、去重窗口、白名单、自然语言提议、群答疑限频、`copysend`、状态机联动；所有审计前缀/actor/暂停原因/拒绝告警文案由 `ChannelProfile` 注入 | QQ 侧用 `ChannelProfile(name="qq", audit_prefix="qq", actor_prefix="qq", pause_reason_prefix="qq_", ...)` 跑通全部现有 `test_qq_*`；企微侧用 `wecom` profile 跑通新测试 |
| `service/core/notify.py` | **修改** | 保留 `CustomizationNotice`、`EscalationNotice`、`AlertNotice`、`Notifier`；新增 `CompositeNotifier(notifiers)`（按顺序发送、任一失败不影响其他、不抛异常）与共享的文本截断/模板辅助（若与 `qq/notify.py` 重复则抽 `format_*` 到 `core/notify_format.py`） | QQ 现有 `test_qq_notify.py` 不变；`CompositeNotifier` 有单测（全成功/部分失败/异常隔离） |
| `service/core/notify_format.py`（可选） | **新增** | 定制/捞人/告警的纯文本模板（从 `qq/notify.py` 抽离），模板里恢复指令按通道显示（QQ 用 `resume ...`，企微同样用 `resume ...`） | 模板逐字与现有 QQ 输出兼容，避免 QQ 通知快照测试大改 |
| `service/core/audit.py` | **不改** | 继续使用 `AuditEntry` / `AuditSink` | — |
| `service/core/chat.py` / `intent.py` / `context.py` / `learning.py` | **不改** | 群答疑、意图解析、买家上下文、流水协议继续复用 | — |

### 2.2 `service/qq/` — 保持 QQ 行为不变，改成薄封装

| 文件 | 动作 | 写什么 | 验收 |
|---|---|---|---|
| `service/qq/commands.py` | **修改** | 删除重复实现，改为 `from core.commands import ...`（或保留同名导出）；不改变对外 API | `test_qq_commands.py` 全部通过 |
| `service/qq/dispatcher.py` | **修改** | 保留 `CommandDispatcher` 类名与构造参数，内部用 `core.dispatcher.CommandDispatcher` + QQ `ChannelProfile`；现有 `QQCommandEvent` 映射为 `ChannelEvent`；`CommandOutcome` 兼容 | 现有 `test_qq_dispatcher.py`、`test_qq_allow_all_and_roles.py` 全部通过；审计事件名/actor/暂停原因逐条不变 |
| `service/qq/events.py` | **修改** | `QQCommandEvent` 保留；可增加 `to_channel_event()`；解析逻辑不变 | 现有 `test_qq_events.py` 通过 |
| `service/qq/ingest.py` | **修改** | 回复发送仍走 `QQBotClient` 被动回复；`CommandOutcome` 类型改从 `core` 取（兼容导入） | 现有 `test_qq_webhook.py` / `test_qq_ws_worker.py` 通过 |
| `service/qq/notify.py` | **修改** | 模板可委托 `core.notify_format`；`QQGroupNotifier` 仍是 `Notifier` 实现；审计 `qq.notify` / `qq.notify.image` 不变 | 现有 `test_qq_notify.py` 通过 |
| `service/qq/runtime.py` | **修改** | `build_qq_runtime` 继续构造 QQ 客户端/通知器/派发器；可接收共享 `Notifier` 组合（主链路在 `main.py` 组合） | 现有 `test_qq_webhook.py` 启动/半配置测试通过 |
| `service/qq/token.py` / `client.py` / `gateway.py` / `ws_worker.py` / `models.py` / `signature.py` | **不改** | QQ 专有协议与 token 管理不动 | — |

### 2.3 `service/wecom/` — 企业微信适配层（新增目录）

| 文件 | 动作 | 写什么 | 验收 |
|---|---|---|---|
| `service/wecom/__init__.py` | **新增** | 包说明与最小导出（不要 import 重依赖） | `uv run python -c "import wecom"` 通过 |
| `service/wecom/models.py` | **新增** | Pydantic 模型：`AibotFrame`（`cmd`/`headers.req_id`/`body`/`errcode`/`errmsg`）、`AibotMessageBody`（`msgid`、`aibotid`、`chatid`、`chattype`、`from.userid`、`msgtype`、`text`、`mixed`、`image`、`file`、`quote`）、`WecomStatusView`、`WecomSendOutcome`；冻结 dataclass 用于内部结果；宽容解析（`extra="ignore"`/`allow`） | 模型单测覆盖缺字段、未知字段、单聊/群聊、非文本消息 |
| `service/wecom/protocol.py` | **新增** | 常量（默认 WS URL、cmd 名、`chat_type`、消息类型）、`req_id` 生成、`@机器人` 前缀去除（只去开头、可配置）、UTF-8 字节截断（`20480` 字节）、`msgid` 去重键、`stream` 回复帧构造、`aibot_send_msg` 帧构造、`aibot_respond_msg` 帧构造；纯函数、不触网 | 单测：前缀去除、截断按字节不切坏多字节字符、帧 JSON 形状、`finish=true` |
| `service/wecom/events.py` | **新增** | 把 `aibot_msg_callback` / `aibot_event_callback` 解析为 `core.channel.ChannelEvent`；只处理 `chattype=group` 的目标群；`aibotid` 与配置的 BotID 不一致则忽略；`disconnected_event` 单独返回/回调；文本、图文混排（`mixed`）拼文本；`image`/`file` 在群聊标记为不支持或忽略并审计；`@` 前缀处理 | 单测覆盖：群 @ 文本、单聊忽略、非目标群忽略、BotID 不符、`mixed`、`quote`、图片/文件群聊、事件回调、畸形帧 |
| `service/wecom/gateway.py` | **新增** | WebSocket 长连接：连 `wss://openws.work.weixin.qq.com` → `aibot_subscribe`（`bot_id`+`secret`）→ 等 `errcode=0` 回执 → 心跳 `ping`（默认 30s，连续 2 次无回执判死）→ 收帧分发；断线指数退避重连（1s→30s）；认证失败/`disconnected_event` 不抢回；暴露 `connected`、`last_event_at`、`last_error`；审计 `wecom.ws.*` | 本地假 WS 网关单测：订阅帧、心跳、消息产出、断线重连、认证失败、被踢停止重连、Secret 不出现在审计/日志 |
| `service/wecom/client.py` | **新增** | 发送侧：`respond_stream(req_id, text, finish=True)`、`respond_markdown`（若真实环境验证可用）、`send_markdown(chatid, chat_type, text)`、媒体上传 `upload_media`（P2 可先留接口）、`send_image`（P2）；等待同 `req_id` 回执、超时、重试 ≤3；错误摘要脱敏；审计 `wecom.send.*` | 单测：被动回复透传 `req_id`、主动推送 `chatid`/`chat_type=2`、回执超时重试、4xx 不重试、发送失败审计、不泄漏 Secret |
| `service/wecom/ingest.py` | **新增** | 目标群过滤、`msgid` 去重、调用共享 `CommandDispatcher`、有回复则经 `client.respond_stream` 发回；单条异常不抛到 worker；审计 `wecom.event.ignored` / `wecom.command.duplicate` | 单测：目标群/非目标群、重复 `msgid`、指令回复、发送失败、异常隔离 |
| `service/wecom/worker.py` | **新增** | 后台 worker：从 gateway 事件流取 `aibot_msg_callback`，交给 `ingest`；跳过事件回调（除 `disconnected_event` 由 gateway 处理）；单条失败写 `wecom.ws.event_error` 后继续；`start()`/`stop()`/`stop_task` 与 `QQWebSocketWorker` 同约定 | 单测：过滤 READY/事件、单条失败不影响后续、停止可取消 |
| `service/wecom/notify.py` | **新增** | 两个 `Notifier` 实现：`WecomBotNotifier`（`aibot_send_msg`，目标群 `WECOM_TARGET_CHAT_ID`，markdown，文本截断）、`WecomWebhookNotifier`（POST webhook URL，markdown/text，20 条/分钟本地限频，失败审计）；`format_*` 复用 `core.notify_format`；审计 `wecom.notify` / `wecom.notify.failed`；失败返回 False 不抛异常 | 单测：三类通知模板、webhook 请求体、Bot 主动推送、失败/异常隔离、审计无 webhook key |
| `service/wecom/runtime.py` | **新增** | `WecomRuntime`（gateway/client/dispatcher/notifier/worker/status）与 `build_wecom_runtime(settings, machine, audit, human_sender, intent_parser, chat_responder, journal, ...)`；配置校验：Bot 三项全空=关闭、部分=启动失败；仅 webhook=通知可用、指令关闭；WS 被禁但 Bot 已配置→P1 启动失败（提示 URL 回调待实现） | 单测：全空、部分配置、仅 webhook、仅 bot、WS 关闭报错、注入假 client/gateway |
| `service/wecom/config.py`（可选） | **新增** | 若 `config.py` 字段过多，可把 `require_wecom()` / 校验函数放这里 | 被 `config.py` 或 `runtime.py` 调用，避免循环导入 |

### 2.4 `service/config.py`、`service/main.py`、`service/pipeline.py`

| 文件 | 动作 | 写什么 | 验收 |
|---|---|---|---|
| `service/config.py` | **修改** | 新增 `WECOM_*` 字段（见 [`wecom-integration-design.md`](wecom-integration-design.md) §7.5）；`require_wecom()` / `wecom_configured` 辅助；`wecom_admin_ids` property；默认值：`wecom_ws_enabled=True`、`wecom_notify_transport="auto"`、`wecom_max_send_attempts=3`、`wecom_send_timeout_seconds=10.0`、`wecom_notify_text_limit=4000`、`wecom_ws_url="wss://openws.work.weixin.qq.com"`、`wecom_ws_heartbeat_seconds=30.0`、`wecom_reply_window_seconds=86400.0`；NL/群答疑默认关闭；校验半配置 | 单测：字段默认值、半配置报错、webhook-only 合法、三项全空关闭、admin 解析 |
| `service/main.py` | **修改** | `build_app` 中构造 `wecom_runtime`（注入 `machine`、`audit`、`chat_channel`、`intent_parser`、`chat_responder`、`recorder`）；组合通知器：QQ、企微 webhook、企微 bot 用 `CompositeNotifier` 传给 `SupportAgent` 与 `MonitorService`（注意：QQ 现有行为不变，QQ 通知仍只发 QQ；是否同时发企微由配置决定，默认企微未配置不影响）；lifespan 启动 `wecom` worker/gateway 并关闭；`app.state.wecom`；新增 `GET /api/wecom/status`；`/healthz` 增 `wecom_configured`；P2 再加 `POST /api/wecom/events` | 单测：`/api/wecom/status` 未配置/仅 webhook/已配置形状；启动/关闭生命周期；QQ 现有 `test_main.py` / `test_qq_webhook.py` 不变 |
| `service/pipeline.py` | **不改**（除非组合通知需要） | 仍依赖 `core.notify.Notifier`；如组合通知在 `main.py` 完成，管线零改动 | 现有 `test_qq_pipeline.py` 通过 |
| `service/desktop_entry.py` | **修改**（如需要） | 仅当 `wecom` 有新的打包资源/隐式导入时同步；当前纯 Python 包无需额外处理 | 打包后 `backend.exe` 能启动并加载 `wecom` |
| `service/pyproject.toml` | **不改**（P1） | P1 复用 `websockets`、`httpx`、`pydantic`；P2 若需要 AES 解密已有 `cryptography` | `uv run pytest` 不因依赖变化失败 |

> **通知组合的默认语义要在实现时定稿**（本清单建议）：企微未配置 → 只发 QQ；企微已配置 → 除 QQ 外同时发企微（可另加 `WECOM_NOTIFY_ENABLED` 开关，默认 `true`）。若维护者只想「用企微替换 QQ」，可把 `QQ_*` 留空并只配企微；`CompositeNotifier` 天然支持单通道。实现前需在 PR 描述中确认，避免重复通知。

### 2.5 `service/scripts/` — 自检

| 文件 | 动作 | 写什么 | 验收 |
|---|---|---|---|
| `service/scripts/wecom_check.py` | **新增** | 参考 `qq_check.py`：读环境变量 → 建长连接 → 打印连接/订阅结果 → `--watch N` 打印真实 `chatid` 与发送者 `userid`（从审计或回调）→ `--send "自检"` 向目标群发测试消息；不打印 Secret/webhook URL；退出码 0/1/2 | 无凭据时给出清晰错误；假网关单测（可选）；文档有命令示例 |

### 2.6 测试（`service/tests/`）

| 文件 | 动作 | 覆盖 |
|---|---|---|
| `service/tests/test_wecom_protocol.py` | **新增** | 帧构造、`req_id`、`@` 前缀、字节截断、`stream` finish、`aibot_send_msg` 形状 |
| `service/tests/test_wecom_events.py` | **新增** | 文本/群聊/单聊/非目标群/BotID 不符/`mixed`/`quote`/群聊图片/事件回调/畸形帧 |
| `service/tests/test_wecom_gateway.py` | **新增** | 本地假 WS：订阅、心跳、消息产出、断线重连、认证失败、被踢、Secret 不泄漏 |
| `service/tests/test_wecom_client.py` | **新增** | 被动回复透传 `req_id`、主动推送、回执超时/重试、4xx 不重试、失败审计 |
| `service/tests/test_wecom_dispatcher.py` | **新增** | 6 条指令、昵称匹配、白名单拒绝、去重、NL 提议/确认、群答疑限频、copysend 文字/图片（群聊图片应明确失败或忽略）、暂停原因 `wecom_*` |
| `service/tests/test_wecom_notify.py` | **新增** | 三类模板、webhook 请求体/限频、bot 主动推送、失败/异常隔离、无密钥泄漏 |
| `service/tests/test_wecom_config.py` | **新增** | 默认值、全空关闭、半配置失败、仅 webhook、WS 禁用报错 |
| `service/tests/test_wecom_ingest.py` | **新增** | 目标群过滤、去重、回复发送、异常隔离 |
| `service/tests/test_wecom_worker.py` | **新增** | 事件过滤、单条失败继续、停止 |
| `service/tests/test_core_dispatcher.py` | **新增** | 通用派发器与 QQ/企微两种 profile 的差异（审计前缀、actor、暂停原因、拒绝告警文案） |
| `service/tests/test_core_notify.py` | **新增** | `CompositeNotifier` 组合与失败隔离、共享模板 |
| `service/tests/test_qq_*.py` | **不改/小改** | 保证 QQ 行为零回归；如 import 路径变化只改 import，不改断言 |
| `service/tests/test_main.py` / `test_qq_webhook.py` / `test_qq_pipeline.py` | **修改** | 补 `/api/wecom/status`、`healthz.wecom_configured`、启动生命周期；QQ 断言不变 |

> 目标：P1 后端新增测试与现有 576 passed 全部通过；不引入网络访问，全部离线。

### 2.7 桌面端（`desktop/`）

| 文件 | 动作 | 写什么 | 验收 |
|---|---|---|---|
| `desktop/src/shared/config.ts` | **修改** | `AppConfig` 增加 `wecomBotId`、`wecomTargetChatId`、`wecomAdminUserIds`、`wecomAllowAllGroupMembers`、`wecomWsEnabled`、`wecomWsUrl`、`wecomNotifyTransport`、`wecomMaxSendAttempts`、`wecomSendTimeoutSeconds`、`wecomNotifyTextLimit`、`wecomWsHeartbeatSeconds`、`wecomNlEnabled`、`wecomNlConfirmTtlSeconds`、`wecomChatEnabled`、`wecomChatContextEnabled`、`wecomChatMaxChars`、`wecomChatMinIntervalSeconds`、`wecomChatGroupPerMinute`；`SecretStatus` 增加 `wecomBotSecretConfigured`、`wecomWebhookUrlConfigured`；`ConfigSavePayload.secrets` 增加 `wecomBotSecret`、`wecomWebhookUrl`；`DEFAULT_APP_CONFIG` 对齐后端默认值 | `pnpm tsc --noEmit` 通过；单测断言默认值 |
| `desktop/src/main/configStore.ts` | **修改** | `EncryptedSecrets` 增加两个敏感字段；`save()` 只在非空时覆盖（留空=不修改）；`getWecomSecret()`/`getWecomWebhookUrl()`（仅主进程）；`toBackendEnv()` 注入 `WECOM_*`（敏感字段从解密结果取）；`toSecretStatus()` 返回 `wecomBotSecretConfigured` / `wecomWebhookUrlConfigured`；`STRING_LIMITS`/`BOOL_KEYS`/`NUMBER_RULES` 补字段（`wecomMaxSendAttempts` 1..3、超时、文本上限等）；`sanitizeStoredConfig` 默认值补齐 | `configStore.test.ts`：敏感值不写入 `config.json`、重启后从 secrets 注入环境变量、留空不覆盖、非法值报错、状态布尔正确 |
| `desktop/src/main/qqTest.ts` 或新建 `desktop/src/main/wecomTest.ts` | **可选（P2）** | P1 不做「测试连接」——建立临时 WS 会踢掉现有连接，风险高；如 P2 要做，必须提示「同一 BotID 只能一处连接」并在主进程直连、Secret 不出主进程 | P1 不新增 IPC；设置页不显示测试按钮 |
| `desktop/src/main/ipc.ts` / `preload/index.ts` | **仅当需要新 IPC 时** | P1 复用现有 `config:read`/`config:save`，无需新通道；若 P2 加测试连接，必须显式白名单 + session token 校验 | P1 不新增 IPC；现有测试通过 |
| `desktop/src/shared/api.ts` | **修改** | 新增 `WecomStatusResponse`（与 `/api/wecom/status` 字段一致）；`HealthResponse` 可加 `wecom_configured?: boolean` | 类型与后端响应一致 |
| `desktop/src/renderer/api/settings.ts` | **修改** | 新增 `getWecomStatus(signal?)` | 单测 mock 请求路径 |
| `desktop/src/renderer/components/WecomSettingsForm.tsx` | **新增** | 企微配置表单：BotID、Bot Secret（password、只显示已配置/未配置）、目标群 chatid、管理员 userid 白名单、全员可用开关、WS 开关/地址、通知传输方式、webhook URL（password）、NL/群答疑选项、限频/重试/超时；分组/折叠，避免设置页过长；字段与[配置与密钥](configuration.md)对齐 | 组件测试：密钥不回显、留空不提交覆盖、保存 payload 形状、未配置状态提示 |
| `desktop/src/renderer/pages/SettingsPage.tsx` | **修改** | `SettingsTab` 增加 `'wecom'`；Tab 标签「企业微信 Bot 配置」；加载/保存/重启后刷新 `wecomStatus`；错误走 Toast/现有映射；在 Tab 内放 `<WecomSettingsForm>`；不展示 Secret 明文 | `SettingsPage.test.tsx`：新 Tab 渲染、状态查询、保存后清空密钥输入、重启流程 |
| `desktop/src/renderer/api/errors.ts` | **修改**（如需要） | 新增企微相关错误文案（未配置、连接被踢、WS 失败、webhook 限频等） | 映射为可读文案，不暴露原始错误 |
| `desktop/src/renderer/pages/SettingsPage.test.tsx` / `configStore.test.ts` | **修改** | 上述用例 | `pnpm test` 全过 |
| `desktop/src/main/configStore.ts` 的 `config.json` 兼容 | **修改** | 旧配置无 `wecom*` 字段时自动补默认值，不破坏现有用户配置 | 旧配置加载测试 |

> 桌面端约束不变：渲染进程不碰文件系统/环境变量；密钥只存 `safeStorage`；`config.json` 不出现 Secret/webhook URL 明文；不新增依赖（除非维护者确认）。

### 2.8 文档与治理

| 文件 | 动作 | 写什么 | 验收 |
|---|---|---|---|
| `docs/wecom-bot.md` | **新增**（P1 实现时） | 企微接入说明：平台申请、配置表、长连接协议、指令、通知、审计事件、限制（外部群/群聊媒体/主动推送前提/连接唯一性）、排障、测试覆盖、遗留 | 与 `docs/qq-bot.md` 同结构；不写未实现能力 |
| [`wecom-integration-design.md`](wecom-integration-design.md) | **已新增** | 调研结论、通道矩阵、协议、限制、技术栈、配置/接口/审计草案、路线、风险、来源 | 与技术依据一致 |
| [`wecom-implementation-plan.md`](wecom-implementation-plan.md) | **已新增** | 本文件 | 本文件 |
| `README.md` | **已更新** | 项目入口、当前状态、快速开始、测试命令与文档索引；不改动现有 QQ/闲鱼已实现描述 | 读者能区分「已实现」与「规划」 |
| `AGENTS.md` | **已更新** | 必须遵守的规则、确认门槛与专题文档链接；详细内容迁入专题文档 | 规则与代码落点一致 |
| `日志.md` | **已更新** | 追加本次调研与文档重组记录（日期、类型、模型、范围、改动、验证、遗留、提交状态、关联 Issue） | 只追加，不覆盖历史 |
| `.env.example` | **P1 修改**（需确认） | 增加 `WECOM_*` 配置块与注释（不含真实值）；敏感项留空 | 不写入任何真实密钥 |
| `docs/development-plan.md` | **可选** | 如维护者要求，把企微路线写入下一步计划 | 不重复维护两套冲突计划 |

---

## 3. README 与 AGENTS 的文档职责

- `README.md`：面向使用者的项目入口，说明用途、当前能力、快速开始、测试命令和文档索引；企业微信始终标注为未实现。
- `AGENTS.md`：只保留代理必须遵守的规则、确认门槛与交付流程，不再承载大段架构、配置与接口清单。
- 专题文档：`docs/architecture.md`（模块与依赖）、`docs/desktop-development.md`（Electron 安全与开发）、`docs/configuration.md`（配置与密钥）、`docs/api-contracts.md`（接口登记）。
- 本文件保留文件级实施任务、阶段清单、实现细节与待确认事项；技术依据见 [`wecom-integration-design.md`](wecom-integration-design.md)。

## 4. 文档落点

- 企微技术调研：[`wecom-integration-design.md`](wecom-integration-design.md)（原根目录 `tech.md` 迁移）。
- 企微实施计划：[`wecom-implementation-plan.md`](wecom-implementation-plan.md)（原根目录 `add.md` 迁移，本文件）。
- P1 实现时新增 `docs/wecom-bot.md`，登记接入说明、配置、协议、限制、排障与测试覆盖。
- 接口与配置先更新对应专题文档，再同步 README / AGENTS 的必要入口；历史交付记录保存在 [`日志.md`](../../日志.md)，不回改既有条目。

---

## 5. 分阶段 checklist

### P0（已完成）
- [x] 分支 `feat/wecom-wechat-bot`
- [x] `docs/wecom-integration-design.md`
- [x] `docs/wecom-implementation-plan.md`
- [x] `README.md` 更新
- [x] `AGENTS.md` 更新
- [x] `日志.md` 追加
- [ ] 维护者审查；是否提交由维护者决定（不自动 push）

### P1（后端与桌面端设置页已实现；真实群联调待办）
- [x] `core/channel.py`、`core/commands.py`、`core/dispatcher.py` 抽取；QQ 兼容层与现有测试全绿
- [x] `core/notify.py` 组合通知器；`core/notify_format.py` 可选
- [x] `wecom/models.py`、`protocol.py`、`events.py`、`gateway.py`、`client.py`、`worker.py`、`notify.py`、`runtime.py`（入站处理由 `worker.py` 承担）
- [x] `config.py` `WECOM_*` + 启动校验
- [x] `main.py` 装配、`/api/wecom/status`、`healthz`
- [x] `wecom_check.py`
- [x] 全部 `test_wecom_*.py`、`test_core_*.py`；现有 `test_qq_*` 零回归（已补齐 `test_core_notify.py`、`test_core_dispatcher.py`、`test_wecom_runtime.py`、`test_wecom_api.py`）
- [x] `docs/wecom-bot.md`
- [x] 桌面端 `shared/config.ts`、`main/configStore.ts`、`shared/api.ts`、`renderer/api/settings.ts`、`components/WecomSettingsForm.tsx`、`pages/SettingsPage.tsx`、测试
- [x] README / AGENTS / `.env.example` / `日志.md` 更新为实现状态及当前边界
- [x] 后端 `ruff check . && mypy . && pytest`；桌面端 `tsc --noEmit && eslint . && vitest run` 全部通过（`mypy` 79 个源文件 0 报错，原先 2 条遗留已消除）；打包冒烟通过（明细见 [`日志.md`](../../日志.md) 2026-12-19 条目）
- [ ] 真实企业群联调（[`wecom-integration-design.md`](wecom-integration-design.md) §10 清单）

### P2（后端媒体与 URL 回调已完成）
- [x] 群机器人图片通知（base64 + md5，≤2MB）
- [x] 智能机器人媒体上传（init/chunk/finish）+ 发送 image/file
- [x] 单聊图片/文件/语音/视频入站解析与 AES 解密辅助（按官方加解密文档）
- [ ] 图片 `copysend`（先验证群聊入站限制；若不可行，文档明确降级）
- [x] `GET/POST /api/wecom/events`：URL 回调验证、Token 签名、AES-256-CBC 加解密、验签失败 401/审计
- [x] `WECOM_WS_ENABLED=false` 与 URL 回调并存时的启动校验
- [x] 桌面端企微设置页（不提供会踢掉在线连接的「测试连接」按钮，避免连接唯一性冲突）

### P3（可选，微信 1 对 1）
- [ ] 评估微信客服（`service/wecom_kf/`）或公众号（`service/wechat_mp/`）
- [ ] 独立 1 对 1 会话协议，不塞进群指令派发器
- [ ] 公网回调、签名/加密、48h 客服窗口、消息去重
- [ ] 单独文档与测试
- [ ] 个人微信/个人微信群：明确不做

---

## 6. 关键实现细节（给实现者的提示）

1. **`req_id` 生命周期**：入站帧带 `req_id`，被动回复必须原样透传；同一 `req_id` 的多帧要串行并等回执；P1 只发一帧 `finish=true`。主动推送用新生成的 `req_id`。
2. **`msgid` 去重**：企微 `msgid` 对应 QQ `event_id`；去重窗口可复用派发器现有 `OrderedDict` 逻辑（默认 256）。
3. **`@` 前缀**：群消息 `text.content` 可能以 `@机器人名 ` 开头；只去开头一个，避免误删正文里的 `@`。实际格式用真实消息校准。
4. **目标群**：只处理 `chatid == WECOM_TARGET_CHAT_ID` 的群；其它群忽略并审计 `wecom.event.ignored`。单聊（无 `chatid` 或 `chattype=single`）P1 忽略（P2 再评估）。
5. **BotID 校验**：入站 `aibotid` 与配置 `WECOM_BOT_ID` 不一致则忽略并审计。
6. **被踢**：收到 `disconnected_event` 后停止重连，写 `wecom.ws.disconnected`，状态接口暴露 `last_ws_error`；不要自动重连把对方踢回去。重启或用户显式操作才重新订阅。
7. **心跳**：30s 一次 `ping`；连续 2 次无回执判死并重连；发送前检查未回执计数（参考第三方实现，以官方为准）。
8. **发送重试**：网络错误/回执超时最多 3 次；平台明确拒绝（4xx/业务错误码）不重试；每次失败/重试写审计，但只记错误摘要，不记 Secret。
9. **文本截断**：按 UTF-8 字节截断到 ≤20480；通知文本默认 4000 字符也要按字节校验；截断不能切坏多字节字符。
10. **限频**：webhook 20 条/分钟（本地滑动窗口）；智能机器人每会话 30 条/分钟/1000 条/小时（可先依赖平台报错 + 审计，P1 至少做 webhook 本地限频）。
11. **通知组合**：默认企微未配置不影响 QQ；QQ 未配置也不影响企微；两者都配置时是否同时发需在 PR 确认。不要因为企微失败而阻断 QQ 或主链路。
12. **桌面端密钥**：`wecomWebhookUrl` 是含 key 的 URL，按 Secret 处理；`toBackendEnv` 解密注入；状态只显示布尔。
13. **测试隔离**：不要在单测中连接真实 `wss://openws.work.weixin.qq.com`；用本地假 WS 服务或注入 fake gateway/client。
14. **不要改 `.env`**：agent 不得修改 `.env`；`.env.example` 变更需维护者确认。
15. **不要提前声明已实现**：README/AGENTS/桌面端/接口文档在 P1 代码与测试通过前保持「规划」。

---

## 7. 验证命令

```powershell
# 后端（P1 实现后）
cd service
uv run ruff check .
uv run mypy .
uv run pytest

# 桌面端（P1 实现后）
cd desktop
pnpm lint
pnpm tsc --noEmit
pnpm test

# 企微自检（P1 实现后）
cd service
uv run python scripts/wecom_check.py
uv run python scripts/wecom_check.py --watch 60
uv run python scripts/wecom_check.py --send "自检"
```

> P0 仅文档改动：至少运行 `git diff --check` 与人工核对链接/文件路径；不改代码无需跑 pytest，但如维护者要求仍可跑全量测试。

---

## 8. 需要维护者确认的事项

1. 是否同意 P1 先做**企业微信智能机器人长连接 + 群机器人 webhook 通知**，并接受「只支持企业内部群、外部群不支持」这一边界？
2. 同时配置 QQ 与企微时，通知是**同时发两个通道**还是**择一**？默认建议：企微未配置→QQ；企微已配置→两者都发（可另加开关）。
3. 是否需要把 QQ 指令派发器抽取到 `core/`（改动较大但避免复制 776 行），还是接受短期在 `wecom/` 内复制一份派发逻辑（更快但长期维护成本高）？建议抽取。
4. 是否接受 P1 不做「测试连接」按钮（临时长连接会踢掉现有连接）？
5. 桌面端新增企微设置字段较多，是否接受新增 `WecomSettingsForm.tsx` 组件与 `wecom` Tab？
6. 是否需要现在就在 `.env.example` 预置 `WECOM_*` 空配置（需确认后修改）？
