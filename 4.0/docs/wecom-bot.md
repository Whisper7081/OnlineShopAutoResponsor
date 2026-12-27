# 企业微信 Bot 接入说明（`service/wecom/`）

> 只使用企业微信官方接口（**智能机器人 WebSocket 长连接** + **群机器人 webhook**），**不接入个人微信或个人微信群，不使用任何逆向/外挂方案**（见 [`AGENTS.md`](../AGENTS.md)）。
> 注：2026-12-19 起 3.0 另按维护者授权支持个人微信号/个人微信群，见 [`wechat-personal.md`](wechat-personal.md)；本文仅描述企业微信模块，以下“不接入个人微信”仅指本模块不处理个人微信。
> 本文档说明 `2.0/service/wecom/` 的实际已实现能力、配置项、协议、通知、指令、审计、自检与待办事项；前期调研见 [`wecom-integration-design.md`](wecom-integration-design.md)，实施任务清单见 [`wecom-implementation-plan.md`](wecom-implementation-plan.md)。

## 1. 能力与平台边界

| 能力 | 现状 |
|---|---|
| 智能机器人 WebSocket 长连接（`wss://openws.work.weixin.qq.com`），无需公网回调 | ✅ 已实现（`service/wecom/gateway.py`） |
| 群指令 `pause` / `resume` / `status` / `reply` / `note` / `copysend` / `help`（共享 `service/core/dispatcher.py` + `WECOM_PROFILE`） | ✅ 已实现 |
| 白名单鉴权（`WECOM_ADMIN_USER_IDS`，可选 `WECOM_ALLOW_ALL_GROUP_MEMBERS=true` 放开全群）与 `msgid` 去重 | ✅ 已实现 |
| 自然语言指令（回显 + 二次确认） | ✅ 已实现（`WECOM_NL_ENABLED` 默认开启；只读 `status` 直接回答） |
| 群内 LLM 答疑与只读买家上下文注入 | ✅ 已实现（`WECOM_CHAT_ENABLED` / `WECOM_CHAT_CONTEXT_ENABLED`，默认关闭） |
| 三条通知链路（定制订单 / 捞人 / 异常告警）：群机器人 webhook（本地 20 条/分钟限频）与智能机器人主动推送 | ✅ 已实现（`service/wecom/notify.py`） |
| 与 QQ 通知通道并行组合（`CompositeNotifier`，单通道失败互不影响） | ✅ 已实现（`service/main.py`） |
| 接入自检脚本 `service/scripts/wecom_check.py`（配置检查 / `--watch` / `--send`） | ✅ 已实现 |
| `GET /api/wecom/status` 与 `/healthz.wecom_configured` | ✅ 已实现 |
| URL 回调模式（`GET/POST /api/wecom/events`，Token 签名 + AES-256-CBC 加解密） | ✅ 已实现（`service/wecom/crypto.py`、`service/main.py`） |
| 群机器人图片通知（base64 + md5，≤2MB）、智能机器人分片上传与发送 `image`/`file`、单聊媒体提取与 AES 解密辅助 | ✅ 已实现（`service/wecom/media.py`、`client.py`、`notify.py`、`events.py`） |
| 桌面端企业微信配置页（`WecomSettingsForm` / `configStore` 注入 `WECOM_*` 与 `safeStorage` 加密） | ✅ 已实现（设置页「企业微信 Bot 配置」Tab） |
| 微信公众号 / 微信客服 / 小程序客服（1 对 1 会话） | ⏳ P3 可选评估 |
| 个人微信 / 个人微信群 | ❌ 不做 |

**必须知晓的平台限制**：

- 智能机器人仅支持**企业内部群**，不支持外部群。
- 群聊入站仅处理**文本（`text`）与图文混排（`mixed`，只提取文本段）**；单聊（`chattype != "group"`）、非目标群、`aibotid` 不一致的消息都会被忽略。
- **同一 `BotID` 同时只能保持一条长连接**：收到 `disconnected_event` 后网关会立即停止重连，避免把另一端踢下线；因此 P1 不提供「临时测试连接」按钮。
- 群机器人 webhook URL 含密钥参数，属于敏感凭据；后端仅从环境变量读取，不写入审计摘要或状态接口响应。

## 2. 环境变量配置

后端只从环境变量读取配置（本地 CLI 可参考 `2.0/service/.env.example`，不得提交真实 `.env`）。

| 环境变量 | 默认值 | 说明 |
|---|---|---|
| `WECOM_BOT_ID` | `""` | 企业微信智能机器人 BotID（与下方两项同时配置以启用长连接） |
| `WECOM_BOT_SECRET` | `""` | 智能机器人 Secret（`SecretStr`，不入日志/审计） |
| `WECOM_TARGET_CHAT_ID` | `""` | 允许接收指令与推送通知的企业内部群 `chatid` |
| `WECOM_ADMIN_USER_IDS` | `""` | 允许执行群指令的成员 `userid`，逗号分隔；**留空且未开启全员开关时拒绝所有指令** |
| `WECOM_ALLOW_ALL_GROUP_MEMBERS` | `false` | 是否允许目标群所有成员执行指令；默认 `false`（仅白名单） |
| `WECOM_WEBHOOK_URL` | `""` | 企业微信群机器人 webhook URL（`SecretStr`；仅配置本项时，通知可用但指令关闭） |
| `WECOM_CALLBACK_TOKEN` | `""` | URL 回调模式的 Token（`SecretStr`，用于 SHA-1 签名校验） |
| `WECOM_CALLBACK_ENCODING_AES_KEY` | `""` | URL 回调模式的 EncodingAESKey（`SecretStr`，43 字符，启动时校验可解码） |
| `WECOM_CALLBACK_RECEIVE_ID` | `""` | URL 回调模式用于校验解密结果的 `receive_id`（可选，留空则不校验） |
| `WECOM_WS_ENABLED` | `true` | 是否启用 WebSocket 长连接；Bot 已配置、关闭长连接且未配置 URL 回调凭据时启动失败 |
| `WECOM_WS_URL` | `wss://openws.work.weixin.qq.com` | 官方 WebSocket 地址 |
| `WECOM_WS_HEARTBEAT_SECONDS` | `30.0` | 心跳间隔（秒）；连续 2 次心跳超时判死并触发重连 |
| `WECOM_MAX_SEND_ATTEMPTS` | `3` | 发送重试上限（代码钳制为 1–3） |
| `WECOM_SEND_TIMEOUT_SECONDS` | `10.0` | 单次发送/订阅回执超时（秒） |
| `WECOM_NOTIFY_TEXT_LIMIT` | `4000` | 单条通知最大文本长度 |
| `WECOM_NOTIFY_TRANSPORT` | `auto` | 通知传输方式：`auto` / `webhook` / `bot`（`auto` 且配了 webhook 时优先走 webhook，否则走 bot 主动推送） |
| `WECOM_NL_ENABLED` | `true` | 是否开启自然语言指令（回显 + 二次确认） |
| `WECOM_NL_CONFIRM_TTL_SECONDS` | `120.0` | 自然语言提议确认有效期（秒） |
| `WECOM_CHAT_ENABLED` | `false` | 是否开启群内 LLM 答疑 |
| `WECOM_CHAT_MAX_CHARS` | `300` | 群答疑最大回复字符数 |
| `WECOM_CHAT_MIN_INTERVAL_SECONDS` | `5.0` | 同一成员两次群答疑最小间隔（秒） |
| `WECOM_CHAT_GROUP_PER_MINUTE` | `20` | 单群每分钟群答疑上限 |
| `WECOM_CHAT_CONTEXT_ENABLED` | `false` | 是否在群答疑中注入只读、脱敏的买家上下文 |

**启动校验规则（`Settings.require_wecom()`）**：

1. `WECOM_BOT_ID`、`WECOM_BOT_SECRET`、`WECOM_TARGET_CHAT_ID` 与 `WECOM_WEBHOOK_URL` 全空 → 企微整体关闭，不影响服务启动。
2. 仅配置 `WECOM_WEBHOOK_URL` → 合法；仅启用通知能力，`commands_ready=false`，不建立长连接。
3. 填写了 Bot 三项中的任意一项但未填全 → 启动抛出 `ConfigError` 并列出缺少的变量名。
4. 配置了 `WECOM_CALLBACK_TOKEN` 或 `WECOM_CALLBACK_ENCODING_AES_KEY` 之一 → 视为启用回调模式，两者必须齐全且 `WECOM_CALLBACK_ENCODING_AES_KEY` 可解码，否则启动失败。
5. 启用回调模式时必须配置 `WECOM_TARGET_CHAT_ID`，否则启动失败。
6. Bot 已配置、`WECOM_WS_ENABLED=false` 且未配置完整回调凭据 → 启动抛出 `ConfigError`（提示启用长连接或补齐回调凭据）。

状态检查：

```bash
curl -s http://127.0.0.1:10086/healthz          # 包含 wecom_configured
curl -s http://127.0.0.1:10086/api/wecom/status # 配置、白名单数、长连接与传输方式（不含密钥/URL）
```

## 3. 群指令、自然语言指令与群答疑

企业微信复用 `service/core/dispatcher.py` 的 `CommandDispatcher`，通过 `WECOM_PROFILE` 与 QQ 区分审计前缀、操作者与暂停原因：

| 维度 | QQ（`QQ_PROFILE`） | 企业微信（`WECOM_PROFILE`） |
|---|---|---|
| 审计事件前缀 | `qq.*` | `wecom.*` |
| 操作者 `actor` | `qq:<openid>` | `wecom:<userid>` |
| 暂停原因前缀 | `qq_` | `wecom_`（`wecom_command` / `wecom_human_reply` / `wecom_human_note` / `wecom_human_copy`） |
| 管理员配置提示 | `QQ_ADMIN_USER_IDS` | `WECOM_ADMIN_USER_IDS` |

支持指令：`pause`、`resume`、`status`、`reply`、`note`、`copysend`、`help`（详细语义与买家昵称精确匹配规则同 [`qq-bot.md`](qq-bot.md) §3）。

- `WECOM_NL_ENABLED=true`：白名单成员发送自然语言请求后，先回显理解结果，等待同一发送者在 TTL 内回复确认词（如 `yes` / `确认`）才执行。
- `WECOM_CHAT_ENABLED=true`：白名单成员的普通提问经 LLM 回答到群里，不写入买家会话历史，也不修改会话状态；按人限频与按群限流。
- 注意：群聊入站解析（`service/wecom/events.py`）当前只提取 `text` 与 `mixed` 中的文本段，不会提取入站图片附件。

## 4. 通知链路与传输方式

`service/wecom/notify.py` 提供两个 `Notifier` 实现，失败均只落审计并返回 `False`，不抛出异常打断主链路：

- **`WecomWebhookNotifier`**：向 `WECOM_WEBHOOK_URL` POST `msgtype="markdown"` 消息；内置本地滑动窗口限频（**20 条/分钟**），超限后拒绝发送并写 `wecom.notify.failed` 审计。
- **`WecomBotNotifier`**：通过智能机器人长连接调用 `WecomClient.send_markdown()`（`aibot_send_msg`，`chat_type=2`）主动推送到 `WECOM_TARGET_CHAT_ID`。
- **与 QQ 并行**：`service/main.py` 使用 `core.notify.CompositeNotifier` 组合所有已启用的通知器，单个通道失败或抛异常不影响其他通道。

## 5. 长连接协议与被踢处理

`service/wecom/gateway.py` 与 `service/wecom/protocol.py` 实现官方 WebSocket 长连接：

1. 连接 `WECOM_WS_URL` 后发送 `aibot_subscribe`（携带 `bot_id` 与 `secret`），等待 `errcode == 0` 的订阅回执。
2. 读循环按 `WECOM_WS_HEARTBEAT_SECONDS` 发送 `ping` 心跳；收到 `pong` 重置计数，连续 2 次超时判死并按指数退避重连（1s → 30s）。
3. 收到 `aibot_msg_callback` 时透传 `headers.req_id`，`WecomWorker` 按 `msgid` 去重（最近 256 条）后交给 `CommandDispatcher`；有回复时经 `aibot_respond_msg`（`msgtype="stream"`、`finish=true`）原样回传 `req_id`。
4. 文本按 UTF-8 字节截断至 `20480` 字节以内，不会截坏多字节字符。
5. 收到 `aibot_event_callback` 的 `disconnected_event` 时，记录 `last_disconnect_reason="disconnected_event"` 并停止重连，写入 `wecom.ws.disconnected` 审计。
6. `WecomClient` 对超时或非 4xx 错误最多尝试 `WECOM_MAX_SEND_ATTEMPTS` 次（上限 3）；`40000 <= errcode < 50000` 的平台业务错误不重试。

> **URL 回调模式**：`GET /api/wecom/events` 做回调地址校验（`msg_signature` / `timestamp` / `nonce` 验签后解密 `echostr` 并原样返回），`POST /api/wecom/events` 接收加密消息、复用共享 `CommandDispatcher` 并返回加密 `stream` 回复。两处路由始终注册：未配置回调凭据返回 409，验签或解密失败返回 401 并写 `wecom.webhook.signature_denied` / `wecom.webhook.validation` 审计；启用回调模式需配齐 `WECOM_CALLBACK_TOKEN`、`WECOM_CALLBACK_ENCODING_AES_KEY` 与 `WECOM_TARGET_CHAT_ID`。接口登记见 [`api-contracts.md`](api-contracts.md)。

## 6. 审计事件与安全

| 事件 | 触发时机 |
|---|---|
| `wecom.ws.connected` / `wecom.ws.subscribed` | WebSocket 建立连接 / 订阅成功 |
| `wecom.ws.heartbeat_missed` / `wecom.ws.error` / `wecom.ws.reconnect` | 心跳超时 / 连接或订阅异常 / 准备重连 |
| `wecom.ws.disconnected` | 长连接被新连接替代，已停止自动重连 |
| `wecom.ws.event_error` | 单条入站消息处理异常（已隔离，不拖垮 worker） |
| `wecom.command` / `wecom.command.denied` / `wecom.command.duplicate` | 指令执行 / 非白名单拒绝 / 重复 `msgid` 忽略 |
| `wecom.nl.*` / `wecom.chat` | 自然语言提议与确认 / 群内答疑 |
| `wecom.send.reply` / `wecom.send.push` / `wecom.send.failed` | 被动回复成功 / 主动推送成功 / 发送失败 |
| `wecom.notify` / `wecom.notify.failed` | 通知送达 / 通知失败或超过 webhook 20 条/分钟限频 |
| `wecom.webhook.signature_denied` / `wecom.webhook.validation` | URL 回调验签失败 / 回调参数缺失或解密失败 |
| `wecom.media.upload` / `wecom.media.failed` | 智能机器人媒体分片上传成功 / 失败 |

凭据安全：Bot Secret 与 webhook URL 均以 `SecretStr` 存储，不会出现在 `/api/wecom/status` 响应或审计 `summary` 中。

## 7. 自检脚本

在 `2.0/service/` 目录下执行：

```powershell
# 仅检查配置完整性（不触网）
uv run python scripts/wecom_check.py

# 等待最多 60 秒并打印目标群入站消息（掩码展示 chatid / userid）
uv run python scripts/wecom_check.py --watch 60

# 向目标群发送一条主动测试消息
uv run python scripts/wecom_check.py --send "企微自检"
```

退出码：`0` 通过；`1` 配置不完整、连接/等待/发送失败或用户中断。

## 8. 离线测试覆盖

全部位于 `2.0/service/tests/`，不连接真实企微网关、不读取真实 `.env`：

- `test_core_notify.py`：`CompositeNotifier` 空列表、多通道成功、失败/异常隔离
- `test_core_dispatcher.py`：`WECOM_PROFILE` / `QQ_PROFILE` 前缀与暂停原因差异、白名单/全员、去重、自然语言确认、群答疑（注：`help` / `nl_proposed` / `chat` 均为 `handled=False`，`not_admin` 拒绝时仅落审计不回群文本）
- `test_wecom_config.py`：默认关闭、仅 webhook、Bot 半配置、禁用 WS 报错、管理员解析
- `test_wecom_protocol.py`：前缀剥离、UTF-8 按字节截断、帧构造、`text`/`mixed` 与范围过滤
- `test_wecom_gateway.py`：订阅、事件产出、被踢停止重连、连续心跳超时、Secret 不泄漏
- `test_wecom_client.py`：瞬时失败重试、4xx 业务错误不重试
- `test_wecom_worker.py`：消息派发、去重、忽略非目标群与事件回调
- `test_wecom_notify.py`：webhook 请求体、20 条/分钟限频、Bot 主动推送、无密钥泄漏
- `test_wecom_runtime.py`：全空/半配置/仅 webhook/完整 Bot 与通知传输方式装配
- `test_wecom_api.py`：`/healthz.wecom_configured` 与 `/api/wecom/status`（未配置与仅 webhook，不泄漏 URL）
- `test_wecom_callback.py`：URL 回调 GET 校验、验签失败 401 + 审计、POST 指令执行与加密 `stream` 回复
- `test_wecom_media.py`：AES-256-CBC 媒体加解密、图片 payload（base64 + md5）、分片切分、上传 `init → chunk*N → finish`

## 9. 遗留项

1. **群内图片 `copysend`**：群聊入站图片已按附件解析（`service/wecom/events.py`），但官方文档称群聊只推送文本/图文混排；需在真实企业群验证能否收到，再决定保留或降级。
2. **真实企业群联调**：需维护者在真实企业微信内部群验证 `BotID` / `Secret` / `chatid`、管理员 `userid`、主动推送前提与频率限制，以及 URL 回调模式（需公网可达地址）。
3. **微信 1 对 1 通道（P3）**：公众号 / 微信客服 / 小程序客服尚未实现，且不接入个人微信或个人微信群。
