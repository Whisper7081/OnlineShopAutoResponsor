# QQ 官方 Bot 接入说明（`service/qq/`）

> 只走 QQ 官方 Bot API，**不使用任何第三方逆向 QQ 协议**（AGENTS.md §5.8 / §7.3）。
> 本文覆盖：配置、会话指令、三条通知链路、webhook 部署现状、审计事件、排障与遗留项。

## 1. 能做什么 / 不做什么

| 能力 | 现状 |
|---|---|
| 主动把「定制订单 / 捞人 / 异常告警」推到运营群 | ✅ 已实现（`qq.notify`） |
| 群里 `pause` / `resume` / `status {buyer_id}` 指令控制会话 | ✅ 已实现（`POST /api/qq/events` + 白名单） |
| 群消息发送失败重试（≤3 次）并落审计 | ✅ 已实现（`qq.send.*`） |
| 接收官方事件推送（webhook） | ⚠️ 已实现报文解析与指令执行；**回调地址校验（op=13）需要 Ed25519 签名，暂未实现** |
| 主动消息额度 / 被动回复（`msg_id`） | ⚠️ 当前按「主动消息」发送，未携带被动回复 `msg_id`；高频推送需先确认官方额度 |
| 发送图片消息 | ❌ 未实现（定制转发目前输出图片 URL 文本） |

设计约束：QQ 只是**通知通道**，发送失败绝不打断自动回复主链路；凭据只走环境变量，审计与日志里不出现 AppSecret / access_token。

## 2. 配置

| 环境变量 | 必填 | 说明 |
|---|---|---|
| `QQ_BOT_APPID` | 是* | QQ 开放平台机器人 AppID |
| `QQ_BOT_SECRET` | 是* | 机器人 AppSecret（只从环境变量读，会以 `SecretStr` 保存） |
| `QQ_TARGET_GROUP_OPENID` | 是* | 接收通知、发送指令的群 openid |
| `QQ_ADMIN_USER_IDS` | 建议 | 允许发指令的群成员 openid，逗号分隔；**留空 = 所有指令都被拒绝** |
| `QQ_API_BASE` | 否 | 发消息域名，默认 `https://api.sgroup.qq.com`（注意与取 token 的域名不同） |
| `QQ_TOKEN_URL` | 否 | 取 access_token 地址，默认 `https://bots.qq.com/app/getAppAccessToken` |
| `QQ_TOKEN_REFRESH_MARGIN_SECONDS` | 否 | token 提前刷新余量，默认 60s |
| `QQ_MAX_SEND_ATTEMPTS` | 否 | 发送尝试次数，默认 3（硬上限也是 3） |
| `QQ_SEND_TIMEOUT_SECONDS` | 否 | 单次 HTTP 超时，默认 10s |
| `QQ_NOTIFY_TEXT_LIMIT` | 否 | 单条通知最大字符数，默认 800，超长截断 |

\* 三项**必须同时配置**：全空 → QQ 通知整体关闭（本地开发不需要 QQ 凭据，服务照常启动）；
只配了一部分 → 启动失败并报 `QQ Bot 配置不完整，缺少: ...`（不做静默降级）。

判断是否就绪：

```bash
curl -s http://127.0.0.1:8000/healthz       # qq_configured
curl -s http://127.0.0.1:8000/api/qq/status # configured / group_configured / admin_count / commands_ready
```

> `QQ_ADMIN_USER_IDS` 用的是群成员 openid（官方事件里的 `author.member_openid`），不是 QQ 号。
> 上线前先在群里发一条 `/help`，从审计 `qq.command.denied` 的 `extra.sender_id` 里拿到自己的 openid 再填白名单。

## 3. 群指令

| 指令 | 行为 | 成功回复示例 |
|---|---|---|
| `/pause {buyer_id}` | 暂停该会话自动回复（原因 `qq_command`），之后买家消息只记录不回复 | `✅ 已暂停 buyer-1 的自动回复（原因：qq_command）` |
| `/resume {buyer_id}` | 恢复自动回复；回显历史条数与**口径基准**（最近一条真人回复） | `✅ 已恢复 buyer-1 的自动回复` + `口径基准：最近真人回复「…」` |
| `/status {buyer_id}` | 查询状态、暂停原因与最近 3 条消息 | `ℹ️ 会话 buyer-1：paused …` |
| `/help` | 用法说明 | 指令清单 |

细节：

- 前缀 `/` 可省略（`pause buyer-1` 同样生效）；`／` 全角斜杠也兼容；指令名大小写不敏感；自动去掉 `@机器人` 前缀。
- 群里普通聊天（首个词不是指令）**不会被当成指令**，也不写审计，避免刷屏。
- 指令发送者必须在 `QQ_ADMIN_USER_IDS` 白名单；否则指令被忽略，写审计 `qq.command.denied`，并向群里发一条拒绝告警，**不做任何状态变更**。
- 同一条事件（`event_id`）重复推送只处理一次（最近 256 条去重），防止 webhook 重试造成重复操作。
- 非法参数（缺 buyer_id、参数过多、buyer_id 含非法字符）只回用法提示，不触碰会话。
- 只接受配置的 `QQ_TARGET_GROUP_OPENID` 群；其它群的事件直接忽略并审计。

恢复后的口径一致：`resume` 之后 Agent 生成回复时，会把最近一条真人回复作为「[口径基准]」注入提示词（`pipeline.py::_format_human_baseline`），要求不矛盾、不重复承诺。

## 4. 三条通知链路

实现：`qq/notify.py`（格式化 + 发送 + 审计），触发点：`pipeline.py`。

| 链路 | 触发条件 | 模板要点 |
|---|---|---|
| 定制订单转发 | 买家发图片/附件，或文本含「定制 / 定做 / 订做」 | 买家昵称+buyer_id、商品ID、买家原话、图片 URL（最多列 3 张）、提示人工确认且不承诺价格/交期 |
| 捞人报告 | Agent 护栏拦截（价格/交期/绝对化…）、LLM 失败 | 买家、商品ID、原因、最后一条消息、恢复指令 `resume {buyer_id}` |
| 异常告警 | 非白名单指令被拒等需要人工确认的事件 | 标题、详情、对象，并明确「仅告警，不自动处置」 |

通知失败：客户端内部重试 ≤3 次；仍失败 → 审计 `qq.send.failed`，通知器再记一条 `qq.notify`（`result=failed`），**不抛异常**，买家侧回复不受影响。
若通知实现意外抛异常，管线会兜底写 `notify.error` 审计并继续。

## 5. 事件接收（webhook）

`POST /api/qq/events`，请求体是官方回调报文：

```json
{"op":0,"id":"...","t":"GROUP_AT_MESSAGE_CREATE","d":{"id":"...","content":"/pause buyer-1","group_openid":"...","author":{"member_openid":"...","id":"..."}}}
```

处理逻辑：`qq/events.py` 解析 → `qq/dispatcher.py` 白名单/去重/状态机 → 返回文本由 webhook 接口发回群里；响应体 `{ok, handled, replied, reason}`。

**现状与安全边界**

1. 需要把本服务的 `/api/qq/events` 暴露到公网（QQ 开放平台要求 HTTPS 回调地址），本机开发可用内网穿透；服务本身不提供公网入口。
2. 官方在配置回调地址时会发 `op=13` 校验事件，需要对 `plain_token` 做 **Ed25519 签名**回包。当前未实现（需要新增加密依赖，按 AGENTS.md §5.8 需先确认），接口返回 **HTTP 501** 并写审计 `qq.webhook.validation`，**不会假装成功**。
3. 在签名校验补齐之前，webhook 的安全性由两道业务约束兜底：只接受 `QQ_TARGET_GROUP_OPENID` 群的事件、只执行 `QQ_ADMIN_USER_IDS` 白名单成员的指令；其余一律忽略并审计。**不要**在没有签名校验的情况下把该接口暴露给非受信网络并配置宽松白名单。
4. 本地联调（无公网回调）可直接 POST 模拟报文，见 §7。

## 6. 审计事件一览

| 事件 | 何时写 | 关键字段 |
|---|---|---|
| `qq.token.fetched` | access_token 刷新成功 | `ttl_seconds` |
| `qq.token.failed` | 取 token 失败（网络/HTTP/解析） | `summary`（状态码+错误码，无密钥） |
| `qq.send` | 群消息发送成功 | `attempts`、`message_id` |
| `qq.send.retry` | 一次尝试失败、准备重试 | `attempt`、`reason` |
| `qq.send.failed` | 3 次内仍未发出 | `attempts`、`summary` |
| `qq.notify` | 三类通知的结果（成功/失败） | `kind`（customization/escalation/alert）、`attempts`、`error` |
| `qq.command` | 指令执行成功 | `command`；`actor=qq:{sender}` |
| `qq.command.denied` | 非白名单成员发指令 | `sender_id`、`event_id` |
| `qq.command.invalid` | 指令参数非法 | `summary` |
| `qq.command.failed` | 状态机拒绝（如对 auto 会话 resume） | `summary` |
| `qq.command.duplicate` | 重复事件被去重 | `summary=event_id` |
| `qq.event.ignored` | 非目标群 / 不支持的事件类型 | `summary` |
| `qq.webhook.validation` | 收到 op=13 回调校验 | `result=unsupported` |
| `notify.error` | 通知实现意外抛异常 | `summary` |

`session.pause` / `session.resume` 由会话状态机另行记录（`actor=qq:{sender}`、`reason=qq_command`），满足「状态切换必须落审计」。

## 7. 本地联调

```powershell
# 1) 配好 .env 中的 QQ 三项 + 管理员白名单（可从 QQ_TARGET_GROUP_OPENID 只填目标群；
#    没有真实凭据时也可以在测试里注入假客户端，见 tests/test_qq_webhook.py）
cd service; uv run uvicorn main:app --reload --port 8000

# 2) 看状态
curl -s http://127.0.0.1:8000/api/qq/status

# 3) 模拟群里发 /pause buyer-1（注意用 UTF-8 体，PowerShell 的 Invoke-RestMethod 会弄坏中文）
node -e "fetch('http://127.0.0.1:8000/api/qq/events',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({op:0,id:'t1',t:'GROUP_AT_MESSAGE_CREATE',d:{id:'e1',content:'/pause buyer-1',group_openid:process.env.QQ_GROUP,author:{member_openid:process.env.QQ_ADMIN}}})}).then(r=>r.json()).then(console.log)"

# 4) 看审计
Get-Content service\data\audit.jsonl -Tail 20
```

## 8. 测试覆盖（`service/tests/test_qq_*.py`）

| 文件 | 覆盖 |
|---|---|
| `test_qq_token.py` | 缓存命中、字符串 `expires_in`、提前刷新、并发只取一次、失败审计且不泄漏 secret |
| `test_qq_client.py` | 请求形状（URL/Authorization/body）、5xx 与网络错误重试且 ≤3 次、4xx 不重试、401 换 token、文本截断、审计无 token |
| `test_qq_commands.py` | 指令解析宽容度（`/`、全角、@前缀、大小写）、非法参数、普通聊天不误判 |
| `test_qq_dispatcher.py` | 白名单拒绝+告警、幂等去重与窗口、状态机联动、口径基准回复、拒绝不抛异常 |
| `test_qq_notify.py` | 三类模板必含要素、截断、发送失败/异常落审计 |
| `test_qq_pipeline.py` | 定制转发、捞人报告、通知故障隔离、真人回复口径基准注入 |
| `test_qq_webhook.py` | 未配置 409、半配置启动失败、指令执行、非白名单、op=13 → 501、非目标群/未知事件忽略 |

全部离线运行（`httpx.MockTransport` + 假客户端），不需要真实 AppID/AppSecret 与网络。

## 9. 遗留 / 下一步

1. **Ed25519 回调签名**（`op=13` 校验 + 请求签名校验）：需要新增加密依赖（`cryptography` 或 `PyNaCl`），按 AGENTS.md §5.8 先向维护者确认后再加。
2. **被动回复**：用触发消息的 `msg_id` + `msg_seq` 走被动回复，可回避主动消息额度限制，并让指令回复与提问成对。
3. **图片消息**：定制转发的图片改为官方 `rich_media` / 上传接口发送，而不是只给 URL。
4. **每日总结接入**：等 `service/monitor/` 落地后，通过 `Notifier.send_alert`（或新增 `send_daily_summary`）复用同一发送与审计链路。
5. **额度监控**：主动消息有官方条数限制，建议在 `qq.send.failed` 上做告警聚合，避免高频推送被限流后静默失败。
