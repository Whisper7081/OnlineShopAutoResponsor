# QQ 官方 Bot 接入说明（`service/qq/`）

> 只走 QQ 官方 Bot API，**不使用任何第三方逆向 QQ 协议**（见 [`AGENTS.md`](../AGENTS.md) 的架构与接口规则）。
> 本文覆盖：平台申请清单、配置、会话指令、三条通知链路、事件接收（WebSocket / webhook）、
> 审计事件、排障与遗留项。

## 1. 能做什么 / 不做什么

| 能力 | 现状 |
|---|---|
| 主动把「定制订单 / 捞人 / 异常告警」推到运营群 | ✅ 已实现（`qq.notify`） |
| 群里 `pause` / `resume` / `status {buyer_id}` 指令控制会话 | ✅ 已实现（WebSocket 或 `POST /api/qq/events` + 白名单） |
| 群里 `/reply` 代发到闲鱼买家、`/note` 登记真人口径 → 反馈给客服 Agent | ✅ 已实现（`record_human_reply` + 口径基准注入） |
| 群里 @机器人 说人话（自然语言指令），解析后**回显 + 二次确认**再执行 | ✅ 已实现（`QQ_NL_ENABLED` 默认开启；只读 `status` 直接回答） |
| 群里 @机器人 直接问问题 → LLM 回答（内部运营答疑） | ✅ 已实现（`QQ_CHAT_ENABLED=true`，白名单 + 限频 + 护栏，默认关闭） |
| 群答疑可带**买家会话上下文**（状态/最近消息/真人口径/商品标题，只读脱敏） | ✅ 已实现（`QQ_CHAT_CONTEXT_ENABLED=true`，默认关闭） |
| 群里 `/copysend {buyer_id} …` ：把这条消息的**文字+图片原样转发给闲鱼买家**（不经 LLM 改写） | ✅ 已实现（文字 + QQ 附件图片；图片按 URL 直发，失败会回显） |
| 自动回复**拟人化节奏**：按字数模拟打字时间再发送 | ✅ 已实现（`HUMANLIKE_TYPING_ENABLED=true`，默认 40ms/字，0.4–4s 钳制） |
| 定制订单：QQ 群通知 + 买家固定话术（来自 `reply-rules.md`） | ✅ 已实现（`## 定制订单话术`，缺省回退内置话术） |
| 群消息发送失败重试（≤3 次）并落审计 | ✅ 已实现（`qq.send.*`） |
| **WebSocket 事件接入**（无需公网回调，`QQ_WS_ENABLED=true`） | ✅ 已实现：Hello/Identify/心跳/Resume 重连/token 失效重取 |
| webhook 回调接入（`POST /api/qq/events`） | ✅ 已实现：Ed25519 回调校验（op=13）与事件请求验签；需要公网 HTTPS 回调地址 |
| 主动消息额度 / 被动回复（`msg_id`） | ✅ 指令与问答回复已走**被动回复**（带触发消息 `msg_id` + `msg_seq`，不消耗主动额度）；捞人/定制等**主动推送**仍受额度限制 |
| 发送图片消息 | ✅ **已实现**：下载 → `POST /v2/groups/{openid}/files` 上传素材 → `msg_type=7` 发送；**不在本地限制大小**（原图直发，超过平台上限时以平台报错为准并审计），只校验 MIME（jpg/png/gif/webp）。定制通知自动发图（最多 3 张）。闲鱼入站图片 URL 做了**尽力提取**（识别 `image.pics` / 图片容器 / `custom.data` 里的 base64 JSON，见 §9 说明），字段是否完全准确待真实推送样本校验 |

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
| `QQ_WS_ENABLED` | 否 | `true` = 启动后主动连官方 WebSocket 网关收事件（**没有公网回调时用这个**）；默认 `false` |
| `QQ_WS_URL` | 否 | 网关地址，默认 `wss://api.sgroup.qq.com/websocket` |
| `QQ_WS_INTENTS` | 否 | 订阅的事件位：群聊/单聊 `1<<25 = 33554432`（默认）；频道消息 `1<<30`，可叠加 |
| `QQ_NL_ENABLED` | 否 | `true` = 开启自然语言指令（白名单成员 @机器人 说人话 → LLM 解析 → 回显确认）；默认 `true` |
| `QQ_NL_CONFIRM_TTL_SECONDS` | 否 | 自然语言提议的确认有效期，默认 120 秒；过期作废 |
| `QQ_CHAT_ENABLED` | 否 | `true` = 群内 LLM 答疑：白名单成员 @机器人 提问 → LLM 回答到群里；默认 `false` |
| `QQ_CHAT_MAX_CHARS` | 否 | 群答疑回答的最大字符数，默认 300 |
| `QQ_CHAT_MIN_INTERVAL_SECONDS` | 否 | 同一个人两次提问的最小间隔（秒），默认 5 |
| `QQ_CHAT_GROUP_PER_MINUTE` | 否 | 单个群每分钟最多回答几次，默认 20（防刷 token） |
| `QQ_CHAT_CONTEXT_ENABLED` | 否 | `true` = 群答疑附带买家会话上下文（只读+脱敏）；默认 `false` |
| `HUMANLIKE_TYPING_ENABLED` | 否 | `true` = 自动回复前按字数模拟打字时间；默认 `true`（测试里关闭） |
| `HUMANLIKE_MS_PER_CHAR` | 否 | 每字毫秒数，默认 40 |
| `HUMANLIKE_MIN_DELAY_MS` / `HUMANLIKE_MAX_DELAY_MS` | 否 | 打字延迟上下限，默认 400 / 4000 ms |

\* 三项**必须同时配置**：全空 → QQ 通知整体关闭（本地开发不需要 QQ 凭据，服务照常启动）；
只配了一部分 → 启动失败并报 `QQ Bot 配置不完整，缺少: ...`（不做静默降级）。
`QQ_WS_ENABLED=true` 但三项没配 → 同样启动失败并明确报错。

判断是否就绪：

```bash
curl -s http://127.0.0.1:10086/healthz       # qq_configured
curl -s http://127.0.0.1:10086/api/qq/status # configured / group_configured / admin_count /
                                            # commands_ready / ws_enabled /
                                            # ws_connected / last_ws_event_at / last_ws_error
```

`/api/qq/status` 里的 `ws_connected` 如实反映网关连接状态（断线重连期间为 `false`），
`last_ws_event_at` 是最近一条事件时间，`last_ws_error` 是最近一次连接/取 token 的错误摘要——真实群排障先看这三个字段。

> `QQ_ADMIN_USER_IDS` 用的是群成员 openid（官方事件里的 `author.member_openid`），不是 QQ 号。
> 上线前先在群里发一条 `/help`，从审计 `qq.command.denied` 的 `extra.sender_id` 里拿到自己的 openid 再填白名单。

## 3. 群指令

| 指令 | 行为 | 成功回复示例 |
|---|---|---|
| `/pause {buyer_id}` | 暂停该会话自动回复（原因 `qq_command`），之后买家消息只记录不回复 | `✅ 已暂停 buyer-1 的自动回复（原因：qq_command）` |
| `/resume {buyer_id}` | 恢复自动回复；回显历史条数与**口径基准**（最近一条真人回复） | `✅ 已恢复 buyer-1 的自动回复` + `口径基准：最近真人回复「…」` |
| `/status {buyer_id}` | 查询状态、暂停原因与最近 3 条消息 | `ℹ️ 会话 buyer-1：paused …` |
| `/reply {buyer_id} {内容}` | **真人接管代发**：把内容经闲鱼通道发给该买家，成功后才记为 `human` 回复并暂停自动回复 | `✅ 已代发给 buyer-1（消息ID：…）并暂停自动回复` |
| `/note {buyer_id} {内容}` | **只登记口径**：真人已在闲鱼侧自己回复过，这里补记一条 `human` 回复并暂停自动回复，供 Agent 对齐口径 | `✅ 已登记真人口径（buyer-1）并暂停自动回复` |
| `/copysend {buyer_id} {内容}` | **原样转发**：把这条指令后面的文字（以及随消息附带的图片）原样发给该买家，记为 `human` 回复并暂停自动回复；文字可为空（仅图片），图片按 QQ 附件的 URL 逐张转发 | `✅ 已原样转发给 buyer-1` + `文字：…` + `图片：成功 2/2 张` |
| `/help` | 用法说明 | 指令清单 |

细节：

- 前缀 `/` 可省略（`pause buyer-1` 同样生效）；`／` 全角斜杠也兼容；指令名大小写不敏感；自动去掉 `@机器人` 前缀。
- 群里普通聊天（首个词不是指令）**不会被当成指令**，也不写审计，避免刷屏。
- 指令发送者必须在 `QQ_ADMIN_USER_IDS` 白名单；否则指令被忽略，写审计 `qq.command.denied`，并向群里发一条拒绝告警，**不做任何状态变更**。
- **`/reply` 与 `/note` 是人工接管闭环的关键**：
  - `/reply` 走 `XianyuChannel.send_to(buyer_id, text)`，要求**此前收到过该买家的消息**（通道用它定位会话）；发送失败不会写历史、不会暂停，群里会收到失败原因；
  - `/note` 不发送任何消息，只写会话历史（`reply.human` 审计）；
  - 两者成功后都会把会话置为 `paused`（原因 `qq_human_reply` / `qq_human_note`），避免 Agent 与真人抢话；处理完用 `/resume` 恢复；
  - `resume` 后 Agent 生成回复时会把最近一条真人回复作为「[口径基准]」注入提示词（`pipeline.py::_format_human_baseline`），要求不矛盾、不重复承诺；
  - 已关闭（`closed`）的会话拒绝这两条指令；内容上限 500 字。
- **`/copysend` 是给群图片设计的**：群里 @机器人 发 `/copysend 12345`（可带文字，也可只带图），
  文字原样发、图片逐张按 URL 发，**不经过 LLM 改写**；图片发送走 `XianyuChannel.send_image_to()`（pyxianyu 按 URL 透传）。
  注意：QQ 图片链接可能带签名/时效，闲鱼侧拉不到时会失败——此时文字照发，图片失败会在群里回显
  `⚠️ 部分图片发送失败`，审计 `qq.copysend` 记录成功/失败张数。
- 同一条事件（`event_id`）重复推送只处理一次（最近 256 条去重），防止 webhook 重试造成重复操作。
- **指令/问答的回复走被动回复**：发送时携带触发消息的 `msg_id` 与 `msg_seq`（同一条消息多次回复时递增），**不消耗主动消息额度**；
  捞人/定制订单/告警这类「买家消息触发的群通知」没有群侧触发消息，只能走主动推送（受官方额度限制）。
- 非法参数（缺 buyer_id、缺内容、参数过多、buyer_id 含非法字符）只回用法提示，不触碰会话。
- 只接受配置的 `QQ_TARGET_GROUP_OPENID` 群；其它群的事件直接忽略并审计。

### 3.1 自然语言指令（可选，`QQ_NL_ENABLED=true`）

管理员在群里 @机器人 说人话，**不会直接执行**，而是先回显「我理解成什么」，等本人回 `yes` 才执行：

```
管理员: @机器人 帮我把 12345 这单先停一下

机器人: 🤔 我理解为：暂停该会话的自动回复（12345）
       理由：管理员要求先停止自动回复
       回复 yes 确认执行 / no 取消（120s 内有效，仅你本人可确认）
       也可以直接用 /pause /resume /status /reply /note 指令。

管理员: yes

机器人: ✅ 已暂停 12345 的自动回复（原因：qq_command）
```

规则：

- **只有白名单成员**的 @ 消息会被送给 LLM 解析；非白名单成员的闲聊既不解析、也不告警（避免刷屏）；
- 提议只对**同一个发送者**有效（防止别人替你点 yes）；默认 120 秒过期（`QQ_NL_CONFIRM_TTL_SECONDS`）；
- 确认前又发新请求 → 旧提议作废、按新请求重新解析；
- 回显内容包含模型给出的 `reason`，人能一眼看出理解对不对；`buyer_id` 必须原样出现在原话里，**模型不得编造**；
- 解析失败 / 模型不可用 / 认不出动作 → 回用法提示，**不做任何操作**；
- 执行仍复用同一套逻辑与审计（`qq.command` 的 `extra.source=natural_language`），所以 `/reply` 依然会真的发到闲鱼买家——这正是必须二次确认的原因。

> 关闭时（默认）行为与之前完全一致：只有 6 条明确指令被处理，其它 @ 消息静默忽略。

### 3.2 群内 LLM 答疑（可选，`QQ_CHAT_ENABLED=true`）

白名单成员 @机器人 问问题，后端用**同一套 LLM 客户端**回答到群里：

```
管理员: @机器人 这个定制单应该怎么回复买家
机器人: 建议先确认刻字内容与材质，再按商品详情说明报价；不承诺交期……
```

规则：

- 只回答问题：**不写买家会话历史、不改会话状态**（审计里只有 `qq.chat`，没有 `session.*`）；
- 只对白名单成员生效；其它人 @ 消息仍然静默忽略；
- **限频**：同一人默认 5 秒一次、单群每分钟 20 次，超了回一句提示并审计 `result=rate_limited`；
- **护栏**：输出先过 `check_reply`（价格/交期/绝对化/隐私/线下交易），不通过就降级为固定话术，绝不外发；
- **长度**：默认 300 字（`QQ_CHAT_MAX_CHARS`），超长截断；
- system prompt 以 `agent/reply-rules.md` 为底座再追加「内部运营群」说明，不另起一套规则；
- 与自然语言指令同时开启时：可执行的指令优先（回显确认），解析不出动作才当普通提问回答。

### 3.3 群答疑带买家上下文（可选，`QQ_CHAT_CONTEXT_ENABLED=true`）

问句里能识别出 `buyer_id` 时（长度 ≥6 且含至少 4 位数字，例如 `123456789 现在什么情况`），
会把该会话的**只读快照**拼进提示词：

```
[买家上下文]（内部只读数据，来自闲鱼客服会话；不要原样复述给买家）
buyer_id：123456789
当前状态：paused（原因：guard:price_commitment）
商品ID：item-9
商品标题：手工皮具钱包 定制刻字
最近真人口径：可以定制，稍后给报价
最近消息：
- 买家：能便宜点吗
- 客服(真人)：可以定制，稍后给报价
```

- 数据来源：会话存储（状态/最近 5 条消息/最近真人回复）+ `pipeline` 登记的商品 ID → `get_item_info` 取标题；
- **只读**：群答疑不写回会话；商品详情拿不到就降级为无标题，不影响回答；
- **脱敏**：手机号、邮箱、≥11 位长数字在拼进提示词前替换为 `***`（防群里截图外流）；
- 上下文加载失败按普通问答处理；模型不得编造上下文之外的信息。

这样两个「LLM」不互相直接对话，而是**读同一份事实**（会话状态机）：群里的人工口径通过 `/note`、`/reply` 写入会话 → 闲鱼客服 LLM 在 `resume` 后拿到口径基准；闲鱼会话事实反过来只读供给群答疑 LLM。

恢复后的口径一致：`resume` 之后 Agent 生成回复时，会把最近一条真人回复作为「[口径基准]」注入提示词（`pipeline.py::_format_human_baseline`），要求不矛盾、不重复承诺。

## 4. 三条通知链路

实现：`qq/notify.py`（格式化 + 发送 + 审计），触发点：`pipeline.py`。

| 链路 | 触发条件 | 模板要点 |
|---|---|---|
| 定制订单转发 | 买家发图片/附件，或文本含「定制 / 定做 / 订做」 | 先尝试把买家图**以图片消息真发到群里**（最多 3 张，**不限文件大小**，超过平台上限由平台报错），再发文字：买家昵称+buyer_id、商品ID、买家原话、图片 URL（最多列 3 张）、提示人工确认且不承诺价格/交期 |
| 捞人报告 | Agent 护栏拦截（价格/交期/绝对化…）、LLM 失败 | 买家、商品ID、原因、最后一条消息、恢复指令 `resume {buyer_id}` |
| 异常告警 | 非白名单指令被拒等需要人工确认的事件 | 标题、详情、对象，并明确「仅告警，不自动处置」 |

通知失败：客户端内部重试 ≤3 次；仍失败 → 审计 `qq.send.failed`，通知器再记一条 `qq.notify`（`result=failed`），**不抛异常**，买家侧回复不受影响。
若通知实现意外抛异常，管线会兜底写 `notify.error` 审计并继续。
图片通知单独记录：每张图一条 `qq.notify.image`（`ok`/`failed`）；图片失败**不影响**文字摘要发送（文字里仍带 URL 兜底）。

## 5. 事件接收（两种方式，二选一）

两条路复用同一套业务处理（`qq/ingest.py`）：解析 → 只认目标群 → 白名单/去重/状态机 → 回复发回群。

### 5.1 WebSocket（推荐：本地/家用电脑，无需公网）

`QQ_WS_ENABLED=true` 后，服务启动即由 `qq/gateway.py` 主动连接官方网关：

```
连接 wss://api.sgroup.qq.com/websocket
  ← op=10 Hello（heartbeat_interval）
  → op=2 Identify（token="QQBot {access_token}", intents=1<<25, shard=[0,1]）
  ← op=0 READY（session_id，事件开始）
  → op=1 心跳（每 heartbeat_interval）   ← op=11 回执
  ← op=0 GROUP_AT_MESSAGE_CREATE（群 @机器人 消息）
断线：优先 op=6 Resume（session_id + 最后 seq）；op=9 / 关闭码 4009 → 清 session 重新 Identify；
     关闭码 4006/4007/4008 → 作废 token 缓存后重连；重连退避 1s 起、上限 30s。
```

无需公网地址、无需 Ed25519 签名；`op=13` 只存在于 webhook 模式。
状态与连接过程都可在审计里看到（`qq.ws.connected / identified / ready / closed / error / token_failed`）。

### 5.2 Webhook（需要公网 HTTPS）

`POST /api/qq/events`，请求体是官方回调报文：

```json
{"op":0,"id":"...","t":"GROUP_AT_MESSAGE_CREATE","d":{"id":"...","content":"/pause buyer-1","group_openid":"...","author":{"member_openid":"...","id":"..."}}}
```

响应体 `{ok, handled, replied, reason}`。

**现状与安全边界**

1. 需要把 `/api/qq/events` 暴露到公网（官方要求 HTTPS 回调地址），本机开发需内网穿透。
2. 官方配置回调地址时会发 `op=13` 校验事件：后端用 Bot Secret 派生 Ed25519 私钥，对 `event_ts + plain_token` 签名并返回 `{plain_token, signature}`。**仅当配置了 `QQ_VALIDATION_TOKEN` 且请求通过查询参数 `validation_token` 或请求头 `X-Xianyu-Validation-Token` 携带匹配令牌时才签名**，未配置或不匹配返回 403 并审计 `qq.webhook.validation_denied`，避免服务被当作签名预言机。事件推送必须带 `X-Signature-Ed25519` 与 `X-Signature-Timestamp`（签名体 = 时间戳 + 原始 body），时间戳须在 `QQ_WEBHOOK_MAX_SKEW_SECONDS`（默认 300 秒）内；验签失败返回 **HTTP 401**，同一 `timestamp:signature` 重放返回 **HTTP 409**。
3. 验签通过后仍有两道业务约束兜底：只接受 `QQ_TARGET_GROUP_OPENID` 群的事件、只执行 `QQ_ADMIN_USER_IDS` 白名单成员的指令；其余忽略并审计。仍建议优先使用 WebSocket 模式。
4. 本地联调（无公网、无凭据）可直接 POST 模拟报文，见 §7。

## 6. 审计事件一览

| 事件 | 何时写 | 关键字段 |
|---|---|---|
| `qq.token.fetched` | access_token 刷新成功 | `ttl_seconds` |
| `qq.token.failed` | 取 token 失败（网络/HTTP/解析） | `summary`（状态码+错误码，无密钥） |
| `qq.send` | 群消息发送成功 | `attempts`、`message_id`、`passive`（1=被动回复/0=主动推送） |
| `qq.send.image` | 群图片发送成功（下载→上传→发送） | `attempts`、`message_id`、`passive`、`content_type`、`bytes` |
| `qq.notify.image` | 定制通知里的单张图片转发结果 | `result`（ok/failed）、`error` |
| `qq.send.retry` | 一次尝试失败、准备重试 | `attempt`、`reason` |
| `qq.send.failed` | 3 次内仍未发出 | `attempts`、`summary` |
| `qq.notify` | 三类通知的结果（成功/失败） | `kind`（customization/escalation/alert）、`attempts`、`error` |
| `qq.command` | 指令执行成功 | `command`；`actor=qq:{sender}` |
| `qq.command.denied` | 非白名单成员发指令 | `sender_id`、`event_id` |
| `qq.command.invalid` | 指令参数非法 | `summary` |
| `qq.command.failed` | 状态机拒绝（如对 auto 会话 resume） | `summary` |
| `qq.command.duplicate` | 重复事件被去重 | `summary=event_id` |
| `qq.event.ignored` | 非目标群 / 不支持的事件类型 | `summary` |
| `qq.webhook.validation` | 收到 op=13 回调校验 | `result=ok/invalid` |
| `qq.webhook.validation_denied` | op=13 未配置令牌或令牌不匹配 | `result=denied`（HTTP 403） |
| `qq.webhook.signature_denied` | 事件推送验签失败 | `result=denied`（HTTP 401） |
| `qq.webhook.replay_denied` | 已验签 webhook 重放 | `result=denied`（HTTP 409） |
| `qq.ws.connected` / `qq.ws.identified` / `qq.ws.ready` | WebSocket 连接、鉴权、READY | `op`（2=Identify / 6=Resume） |
| `qq.ws.closed` / `qq.ws.reconnect` | 正常关闭重连 / 服务端要求重连(op=7) | — |
| `qq.ws.token_failed` / `qq.ws.error` / `qq.ws.event_error` | 取 token 失败 / 连接异常 / 单条事件处理失败 | `close_code`、`summary` |
| `qq.nl.proposed` | 自然语言提议已回显（等待确认） | `kind`、`buyer_id` |
| `qq.nl.confirmed` | 管理员回 yes 确认 | `summary`（动作+买家） |
| `qq.nl.cancelled` | 管理员回 no 取消 | `summary` |
| `qq.nl.none` | 解析不出可执行动作 | `summary`（模型理由） |
| `qq.nl.failed` | 解析器异常（模型不可用/超时） | `summary` |
| `qq.chat` | 群答疑结果 | `result`（ok/rate_limited/error）、`answer_chars` |
| `qq.copysend` | `/copysend` 原样转发结果 | `images_sent`、`images_failed`、`has_text` |
| `notify.error` | 通知实现意外抛异常 | `summary` |

`session.pause` / `session.resume` / `reply.human` 由会话状态机另行记录（`actor=qq:{sender}`、`reason=qq_command|qq_human_reply|qq_human_note`），满足「状态切换与真人回复必须落审计」。

## 7. 本地联调

```powershell
# 0) 首次接入先跑自检脚本（不打印任何密钥）：
cd service
uv run python scripts/qq_check.py                # 只验证 .env 配置 + 取 access_token
uv run python scripts/qq_check.py --watch 60     # 连 WebSocket 并打印真实的
                                                 # group_openid 与发送者 openid（去群里 @机器人 发一句 /help）
uv run python scripts/qq_check.py --send "自检"   # 验证能否向目标群发消息（含重试与审计）
# 退出码：0 通过 / 1 配置或网络问题 / 2 凭据被平台拒绝

# 没有真实凭据也能验证协议层：
uv run pytest -q          # 含 WebSocket 网关/worker 的本地假网关用例

# 1) 配好 .env 中的 QQ 三项 + 管理员白名单，并打开 WebSocket 模式：
#    QQ_WS_ENABLED=true
uv run uvicorn main:app --reload --port 10086

# 2) 看状态（ws_enabled 应为 true）
curl -s http://127.0.0.1:10086/api/qq/status

# 3) 群里 @机器人 发 /help，然后看审计确认事件与指令链路
Get-Content service\data\audit.jsonl -Tail 20

# 4) 可选：不走真实群，直接自造 webhook 报文验证指令链路
#    （注意用 UTF-8 体，PowerShell 的 Invoke-RestMethod 会弄坏中文）
node -e "fetch('http://127.0.0.1:10086/api/qq/events',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({op:0,id:'t1',t:'GROUP_AT_MESSAGE_CREATE',d:{id:'e1',content:'/pause buyer-1',group_openid:process.env.QQ_GROUP,author:{member_openid:process.env.QQ_ADMIN}}})}).then(r=>r.json()).then(console.log)"
```

## 8. 测试覆盖（`service/tests/test_qq_*.py`）

| 文件 | 覆盖 |
|---|---|
| `test_qq_token.py` | 缓存命中、字符串 `expires_in`、提前刷新、并发只取一次、失败审计且不泄漏 secret |
| `test_qq_client.py` | 请求形状（URL/Authorization/body）、5xx 与网络错误重试且 ≤3 次、4xx 不重试、401 换 token、文本截断、审计无 token；图片：下载→上传→`msg_type=7`、被动回复、非图片/超大/下载失败拒发、上传 5xx 重试、401 换 token、缺 file_info 失败 |
| `test_qq_commands.py` | 指令解析宽容度（`/`、全角、@前缀、大小写）、`reply`/`note`/`copysend` 内容与上限、copysend 允许空文字、非法参数、普通聊天不误判 |
| `test_qq_dispatcher.py` | 白名单拒绝+告警、幂等去重与窗口、状态机联动、`/note` 登记口径、`/reply` 代发成功/失败/无通道/已关闭、copysend 文字/图片/仅图片/部分图片失败/空内容/非白名单/已关闭、拒绝不抛异常 |
| `test_qq_events.py` | 群消息 `attachments` 解析：只收图片、字符串宽高、缺 url 跳过、数量上限 |
| `test_qq_notify.py` | 三类模板必含要素、截断、发送失败/异常落审计；定制通知先发图再发文字、图片失败不影响文字、发图张数上限 |
| `test_qq_pipeline.py` | 定制转发、捞人报告、通知故障隔离、真人回复口径基准注入 |
| `test_qq_webhook.py` | 未配置 409、半配置 / WS 未配置启动失败、指令执行、非白名单、op=13 返回签名、无签名/篡改签名 → 401、非目标群/未知事件忽略、WS 启停生命周期 |
| `test_qq_gateway.py` | 本地假网关下的 Hello/Identify/心跳、事件产出、断线 Resume、4006 换 token、token 失败重试、网关→worker 端到端 |
| `test_qq_ws_worker.py` | 事件过滤（READY/进群通知跳过）、非目标群忽略、单条事件失败不影响后续 |
| `test_intent.py` | 意图解析严格 JSON、代码块容错、非法/未知/缺 buyer_id/缺内容 → 一律 NONE、内容截断、LLM 错误外抛 |
| `test_chat.py` | 群答疑：reply-rules 底座、买家上下文注入/无 buyer_id 不加载、护栏兜底、截断、LLM 错误 |
| `test_context.py` | 上下文只读加载、未知买家 None、手机号/邮箱/长数字脱敏、商品标题降级、ItemTracker 容量 |
| `test_qq_dispatcher.py`（自然语言/问答部分） | 提议不执行、确认后执行、取消、过期作废、新请求覆盖、仅本人可确认、非白名单不解析；群答疑白名单/限频/限流/失败兜底 |

全部离线运行（`httpx.MockTransport` + 本地 `websockets` 假网关 + 假客户端），不需要真实 AppID/AppSecret 与公网。

## 9. 遗留 / 下一步

1. **Ed25519 回调签名**（`op=13` 校验 + 请求签名校验）：已实现（`cryptography` 依赖），只有走 webhook 模式时需要；仍需公网 HTTPS 回调地址，没有公网时请用 WebSocket 模式。
2. **主动推送额度**：捞人/定制/告警没有群侧触发消息，只能主动推送，受官方条数额度限制；指令与问答已改被动回复，不再占用额度。额度不足时看审计 `qq.send.failed`，必要时改用「按需查询」（群里 `/status`）替代高频推送。
3. **闲鱼 → QQ 群真图**：QQ 侧**已完成**（下载→上传素材→`msg_type=7`，定制通知自动发图，**不限制文件大小**）；
   闲鱼入站图片 URL 已做**尽力提取**（`pyxianyu_channel._extract_image_urls`：递归识别 `image.pics`、
   `pics/picUrls/images` 等容器、以及 `custom.data` 里的 base64 JSON），并写入 `InboundMessage.image_urls`；
   **仍未用真实推送验证**：如果真实报文字段不在此列，抓一条样本（`scripts/xianyu_probe.py`）后补字段即可，
   QQ 侧无需改动。
4. **copysend 图片的时效风险**：QQ 附件 URL 带签名/过期时间，闲鱼侧拉取失败时只发文字并回显失败；
   后续可加"先下载再转存到 Nginx/对象存储"的兜底（需要存储配置）。
5. **每日总结接入**：等 `service/monitor/` 落地后，通过 `Notifier.send_alert`（或新增 `send_daily_summary`）复用同一发送与审计链路。
6. **额度监控**：主动消息有官方条数限制，建议在 `qq.send.failed` 上做告警聚合，避免高频推送被限流后静默失败。
7. **自然语言指令的风险**：`QQ_NL_ENABLED=true` 会把白名单成员的 @ 消息交给 LLM（有 token 成本），且模型可能理解偏；已用「回显 + 本人确认 + TTL + 不执行未确认提议」兜底，但仍建议只在熟悉的运营群里开启。prompt 位于 `agent/intent.py`，只做意图映射，不属于客服回复规则。
8. **群答疑的成本与隐私**：`QQ_CHAT_ENABLED=true` 后每条白名单提问都会调 LLM（已按人/按群限频）；`QQ_CHAT_CONTEXT_ENABLED=true` 会把买家会话摘要（已脱敏）发进群里的提示词，属于"内部群可见"级别，不要在公开群开启。商品标题来自 `ItemTracker`（进程内，重启后需等该买家再次发消息才有）。
9. **打字延迟的副作用**：`HUMANLIKE_TYPING_ENABLED=true` 会让每条自动回复在发送前等待 0.4–4s（按字数），
   排队消息多时会拉长响应；如觉得慢可调小 `HUMANLIKE_MS_PER_CHAR` 或关闭。

## 10. 附：平台申请操作清单（首次接入）

> 平台菜单名以 QQ 开放平台实际界面为准（https://q.qq.com），下面只列要做的事与拿到的值。

1. **注册开发者**：QQ 开放平台登录 → 开发者资质（个人/企业按平台要求提交）→ 审核通过。
2. **创建机器人应用**：类型选「QQ 群机器人」（群聊场景）。
3. **记录凭据**（只写进 `service/.env`，不要贴到对话/仓库/日志）：
   - `AppID` → `QQ_BOT_APPID`
   - `AppSecret` → `QQ_BOT_SECRET`（可重置；重置后要改 `.env` 并重启）
4. **配置 IP 白名单**：填运行后端的机器的出口公网 IP；家用宽带 IP 变了要回来改，否则取 token / 发消息会失败（审计 `qq.token.failed` / `qq.send.failed`）。
5. **开通群聊能力并加群**：按平台指引开通「群机器人」能力 → 群主/管理员在群设置里把机器人加进目标群（或走平台提供的沙箱群）。
6. **拿 `group_openid`**：两种办法任选
   - **推荐**：填好 AppID/AppSecret 后跑 `cd service && uv run python scripts/qq_check.py --watch 60`，
     在群里 @机器人 发一句 `/help`，脚本会直接打印 `group_openid` 与发送者 openid（即第 7 步要的值）；
   - 或者：平台后台的事件调试/日志里看机器人收到的第一条群消息；
   - 或者：`QQ_TARGET_GROUP_OPENID` 先随便填一个，`QQ_WS_ENABLED=true` 起服务 → 群里 @机器人 发一句 `/help`
     → 审计 `qq.event.ignored` 的 `target` 就是真实 `group_openid` → 改回配置重启。
7. **拿管理员 openid**：同上（自检脚本一次就能打印两个值）；白名单先留空时，群里 @机器人 发 `/help`
   → 审计 `qq.command.denied` 的 `extra.sender_id` → 填进 `QQ_ADMIN_USER_IDS`（逗号分隔）→ 重启。
   注意：**必须**在 `.env` 里填真实值，自检脚本不会写 `.env`（自动化代理不得修改 `.env`，见 [`AGENTS.md`](../AGENTS.md)）。
8. **开启 WebSocket 接入**：`.env` 设 `QQ_WS_ENABLED=true`（`QQ_WS_URL` 用默认值即可）→ 重启 → `/api/qq/status` 的 `ws_enabled` 为 `true`，审计出现 `qq.ws.ready` 即代表已连上并开始收事件。
9. **验证**：群里发 `/status <某个买家ID>` 应收到状态回复；发 `/pause <买家ID>` 应收到「已暂停」并且该买家消息不再自动回复。
