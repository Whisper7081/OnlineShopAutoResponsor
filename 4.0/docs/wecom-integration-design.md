# 企业微信 / 微信接入 Bot 技术方案（调研依据）

> 状态：**调研与方案；2.0 已实现 P1 后端、桌面端设置页与 P2 媒体 / URL 回调**（`service/wecom/` 智能机器人长连接、共享指令派发、群机器人 webhook/机器人推送、媒体上传与图片通知、URL 回调、状态接口与自检脚本）。剩余：真实企业群联调、群内图片 `copysend` 平台限制验证、P3 微信 1 对 1 通道。
> 注：2026-12-19 起 3.0 另按维护者授权新增个人微信号/个人微信群接入，见 [`wechat-personal.md`](wechat-personal.md)；本文以下“不做个人微信”仅指企业微信模块的调研范围，不是 3.0 总规则。
> 本文是 [`wecom-implementation-plan.md`](wecom-implementation-plan.md) 中任务拆分的依据；任何标注「规划 / 待实现」的能力在代码落地并通过测试前，不得在 README、桌面端或接口文档中当作已可用。
>
> 调研时间：2026-12-17（Asia/Hong_Kong）。平台接口与限制会变化，真正接入前请按文末官方链接再复核一次。

## 1. 结论摘要

1. **能复刻 QQ Bot 的官方入口是「企业微信智能机器人」的 API 模式**，而不是常见的「群机器人 webhook」。
   - 智能机器人支持 **WebSocket 长连接**（`BotID + Secret`，无需公网 IP/回调域名），群聊里 **@ 机器人** 的消息会推给开发者，可用同一连接回复、也可主动推送。
   - 它只适合 **企业内部群 + 企业内部成员**；**外部群不支持智能机器人**，也 **不能私聊微信个人用户**。
   - 群聊里只能收到文本/图文混排；图片/文件/语音/视频等消息官方文档标注「仅支持单聊」。因此 QQ 的「群内图片 copysend」在企微群里无法完整复刻。
2. **企业微信群机器人（消息推送 / 原群机器人）webhook 只能发、不能收**，但很适合作为「定制 / 捞人 / 告警」的 **纯通知通道**：
   - 一个 webhook URL 就能往内部群发文本、markdown、图片、图文、文件、语音、模板卡片；每个机器人 20 条/分钟；不能接收成员消息，也不能加入外部群。
   - 它不依赖「机器人先被 @ 过」，适合做通知；智能机器人的主动推送则要求该会话里用户先和机器人交互过。
3. **企业微信自建应用不适合当群指令入口**：它面向成员单聊/应用消息，群消息只支持应用自己创建的内部群，且官方明确不支持外部群，也不能监听任意已有群里的 @ 消息。
4. **微信侧没有「群 Bot」官方 API**：
   - 微信公众号、小程序客服都是 **1 对 1 会话**，不是群聊；回调需要公网 URL，被动回复有 5 秒限制，客服消息有 48 小时 / 条数限制。
   - 微信客服（企业微信「微信客服」）可以服务微信客户，但也是 1 对 1 客服会话，需要回调 URL，和 QQ 群运营不是同一形态。
   - **个人微信没有官方 Bot API**；第三方 iPad 协议、PC Hook、模拟客户端均属逆向/外挂，存在封号与合规风险，本项目不采用（与「不使用第三方逆向 QQ 协议」同一原则）。
5. 因此推荐路线：
   - **P0（本次）**：调研 + 方案 + 文件任务清单 + 更新 README / AGENTS 的规划说明。
   - **P1**：企业微信智能机器人 WebSocket 长连接，复用现有指令派发器，复刻 QQ 的 `pause/resume/status/reply/note/copysend/help`、自然语言指令、群答疑；企业微信群机器人 webhook 作为通知通道（可选）。
   - **P2**：图片/文件媒体转发、URL 回调模式（需要公网，加密验签）、单聊图片、更多通知形态。
   - **P3（可选）**：微信公众号 / 微信客服 / 小程序客服等 1 对 1 微信侧通道；不做个人微信。

**一句话选型**：企业内部运营群 → 企业微信「智能机器人 + WebSocket 长连接」；只需要收通知 → 企业微信群机器人 webhook；对外部微信客户 → 后续评估微信客服；个人微信 → 不做。

## 2. 候选通道矩阵

| 通道 | 能收群里 @ 消息 | 能主动推群 | 接入方式 | 关键限制 | 与 QQ Bot 接近度 | 结论 |
|---|---|---|---|---|---|---|
| 企业微信 **智能机器人**（API 模式） | ✅ 企业内部群 @；单聊 | ✅ `aibot_send_msg`（需该会话先有用户消息） | WebSocket 长连接或 URL 回调（二选一） | 外部群不支持；群聊只收文本/图文混排；一个机器人同时只能一条长连接；回复 24h 窗口；每会话 30 条/分钟、1000 条/小时 | **高**：群 @ 指令 + 被动回复 + 主动通知都能做 | **P1 主通道** |
| 企业微信 **群机器人**（消息推送 / 原群机器人） | ❌ 只能发 | ✅ webhook | 群内添加机器人拿 webhook URL | 只能内部群；不能接收消息；20 条/分钟；图片 base64 ≤ 2MB | 中：只能复刻通知，不能复刻指令/答疑 | **P1 通知通道** |
| 企业微信 **自建应用** | ❌ 任意群 @ 不支持；仅成员发给应用的消息 | 部分：应用消息可发给成员/应用自建群 | 企业微信后台配置应用 + 回调 URL | 不能监听已有群聊；外部群不支持；群聊能力受限 | 低 | 不作为主通道 |
| 企业微信 **微信客服** | 1 对 1 客户会话（非群） | ✅ 客服消息（48h 内） | 回调 URL + `sync_msg` 拉取 | 不是群聊；需公网回调；会话 48h | 低/中：适合客服，不是群运营 | P3 评估 |
| 微信公众号（服务号/订阅号） | 1 对 1 会话（非群） | 客服消息（48h、条数限制） | 公网 URL + XML 回调 | 被动回复 5s；需公网 80/443；订阅号能力受限；不是群 | 低：适合对外客服，不是群运营 | P3 评估 |
| 微信小程序客服 | 1 对 1 客服会话 | 客服消息（48h、5 条/次） | 消息推送 + 客服消息 API | 不是群；需小程序；48h | 低 | 不在本期 |
| 个人微信 / 微信群 | ❌ 无官方 Bot API | ❌ 无官方接口 | 第三方协议/挂机 | 违反平台条款、封号、隐私风险 | 不可控 | **不做** |

> 「外部群」指包含企业外部联系人的群；官方社区答复明确不支持智能机器人与自建应用。外部群与个人微信群都不在官方开放能力内，不能用「换个实现」解决。

## 3. 企业微信智能机器人（P1 主通道）

### 3.1 平台与权限前提

- 在**企业微信管理后台 → 智能机器人**创建机器人，并开启「API 模式」；API 模式只能在 **长连接** 与 **URL 回调** 中二选一，切换模式会使另一种方式失效。
- 长连接需要 `BotID` 与 `Secret`（注意：这是长连接专用 Secret，不是 URL 回调的 `Token` / `EncodingAESKey`）。
- 社区经验：API 模式需要**企业超级管理员**创建/授权；10 人以下的小团队智能机器人可能只允许创建者本人对话。**这两点以实际企业后台为准**，接入前用真实企业账号验证。
- 机器人只能加入**企业内部群**；外部群不支持。群聊中只有 **@ 机器人** 的消息才会推送给开发者。
- 机器人同一时间**只能保持一条有效长连接**；新连接订阅成功会把旧连接踢下线（旧连接收到 `disconnected_event`）。因此桌面端、开发环境、生产环境不能同时连同一个 BotID。

### 3.2 两种事件接入方式

| 维度 | WebSocket 长连接 | URL 回调 |
|---|---|---|
| 地址 | `wss://openws.work.weixin.qq.com` | 自己部署的公网 URL |
| 是否需要公网 | ❌ 不需要，出站连接即可 | ✅ 需要公网可访问 |
| 认证 | `aibot_subscribe`：`bot_id` + `secret` | `Token` + `EncodingAESKey`，消息加密 |
| 实时性 | 好，复用连接 | 一般，每次回调建连 |
| 多实例 | ❌ 单连接，不能多副本同时连 | ✅ 可负载均衡 |
| 本项目阶段 | **P1 实现** | P2 实现（需要公网与加解密） |

> 本文后续以长连接为主；URL 回调的加解密、验签、流式刷新轮询放到 P2，不在 P1 的验收范围内。

### 3.3 帧格式

收发统一为：

```json
{
  "cmd": "aibot_subscribe",
  "headers": { "req_id": "..." },
  "body": { "bot_id": "...", "secret": "..." }
}
```

- 服务端对订阅、心跳、回复帧返回 **无 `cmd`、`req_id` 相同、带 `errcode` / `errmsg`** 的回执；客户端必须等回执后再发同一 `req_id` 的下一帧。
- 回复被动消息时必须**透传入站帧的 `req_id`**；主动推送/上传由客户端自己生成 `req_id`。
- 同一 `req_id` 的流式帧要串行发送，不能并行，避免乱序/丢失。

主要 `cmd`：

| 方向 | cmd | 用途 |
|---|---|---|
| 客户端→ | `aibot_subscribe` | 认证订阅 |
| 客户端→ | `ping` | 心跳（约 30s 一次） |
| 服务端→ | `aibot_msg_callback` | 用户消息（单聊/群聊 @） |
| 服务端→ | `aibot_event_callback` | 进入会话、模板卡片、反馈、连接被踢等事件 |
| 客户端→ | `aibot_respond_msg` | 被动回复（透传入站 `req_id`） |
| 客户端→ | `aibot_send_msg` | 主动推送（`chatid` + `chat_type`） |
| 客户端→ | `aibot_upload_media_init/chunk/finish` | 分片上传临时素材，拿 `media_id` |

### 3.4 入站消息字段（`aibot_msg_callback`）

```json
{
  "cmd": "aibot_msg_callback",
  "headers": { "req_id": "REQUEST_ID" },
  "body": {
    "msgid": "MSGID",
    "aibotid": "AIBOTID",
    "chatid": "CHATID",
    "chattype": "group",
    "from": { "userid": "USERID" },
    "msgtype": "text",
    "text": { "content": "@RobotA /status buyer-1" }
  }
}
```

关键字段：

| 字段 | 说明 |
|---|---|
| `body.msgid` | 回调唯一标识，必须用于去重（平台可能重复推送） |
| `body.aibotid` | 机器人 ID；收到后应与配置的 `BotID` 比对 |
| `body.chatid` | 群聊会话 ID；单聊可能不返回 |
| `body.chattype` | `single` / `group` |
| `body.from.userid` | 发送者 userid。若机器人创建者是超级管理员，通常为明文 userid；否则可能是企业主体下的加密 userid（对同一机器人稳定）。**白名单用实际值** |
| `body.msgtype` | `text` / `image` / `mixed` / `voice` / `file` / `video` |
| `body.text.content` | 文本内容；群聊里可能带 `@机器人名` 前缀 |
| `body.image` / `file` / `video` | 图片/文件/视频的下载 URL + `aeskey`（官方标注图片/文件等**仅单聊**支持） |
| `body.mixed` | 图文混排；群聊支持文本/图文混排 |
| `body.quote` | 引用消息（可选） |
| `body.response_url` | 临时回复 URL（约 5 分钟有效；长连接模式下优先走 WS，仅作兜底） |

事件回调 `aibot_event_callback` 常见 `eventtype`：`enter_chat`、`template_card_event`、`feedback_event`、`disconnected_event`。P1 只处理 `disconnected_event`（停止重连、记录错误），其余记录/忽略。

### 3.5 出站：被动回复

`aibot_respond_msg` 必须透传入站 `req_id`；**收到消息后 24 小时内**可向该会话回复。

P1 文本回复优先使用**流式消息**，但只发一帧最终内容（`finish=true`），不实现 token 级流式：

```json
{
  "cmd": "aibot_respond_msg",
  "headers": { "req_id": "入站 req_id" },
  "body": {
    "msgtype": "stream",
    "stream": {
      "id": "stream-...",
      "finish": true,
      "content": "回复文本（支持 Markdown）"
    }
  }
}
```

- `stream.content` 为**全量内容**（不是增量），单条不超过 **20480 字节**（UTF-8）。
- 从首次发送起 **10 分钟内**必须 `finish=true`；P1 只发最终帧，不触发该超时。
- 官方当前文档说 `aibot_respond_msg` 支持流式、模板卡片、markdown、文件、图片、语音、视频；社区较早的反馈只提到 markdown / 模板卡片。P1 用流式文本（文档最明确）与媒体消息，不依赖有争议的 markdown 直接回复。
- 主动推送 `aibot_send_msg` 用于没有触发消息的场景（定制、捞人、告警），见 §3.6。

### 3.6 出站：主动推送

```json
{
  "cmd": "aibot_send_msg",
  "headers": { "req_id": "客户端生成" },
  "body": {
    "chatid": "CHATID",
    "chat_type": 2,
    "msgtype": "markdown",
    "markdown": { "content": "**通知**\n..." }
  }
}
```

- `chat_type`：`1` 单聊、`2` 群聊；群聊填回调里的 `chatid`。
- 支持 `markdown`、`template_card`、`file`、`image`、`voice`、`video`。
- **前提**：该会话里用户必须先和机器人交互过（发过消息）。对从未交互的群/成员，主动推送可能失败。
- 频率限制：无论回复还是主动推送，给某个会话发送 **30 条/分钟、1000 条/小时**。
- 若只配置了企业微信群机器人 webhook，通知可以绕过「先交互」限制，见 §4。

### 3.7 媒体

- 上传：`aibot_upload_media_init` → `aibot_upload_media_chunk` × N → `aibot_upload_media_finish`，拿到 `media_id`。
- 约束（官方 SDK / 社区协议整理，落地前以官方文档复核）：
  - 单分片 ≤ 512KB（Base64 编码前），最多 100 片；
  - 图片 ≤ 2MB（png/jpg/gif 等，具体 MIME 以平台为准）；
  - 文件 ≤ 20MB、视频 ≤ 10MB、语音 ≤ 2MB；
  - `media_id` 有效期约 3 天；上传会话有效期约 30 分钟。
- 发送：被动回复用 `aibot_respond_msg` + `{msgtype: "image", image: {media_id}}`（同一 `req_id`，流式先 finish 再追加媒体）；主动推送用 `aibot_send_msg`。
- 旧协议里的 `stream.msg_item` 图片内联方式已被官方弃用/不推荐，P1 不采用。
- 入站图片/文件：长连接下 URL 带 `aeskey`，下载后需按平台规则解密（AES-256-CBC，key 为 base64 解码后的 32 字节，IV 为 key 前 16 字节，PKCS#7 填充到 32 字节块；以官方加解密文档为准）。P1 群聊不依赖入站图片；单聊媒体放 P2。

### 3.8 频率、窗口与连接约束汇总

| 约束 | 数值/行为 | 对实现的影响 |
|---|---|---|
| 被动回复窗口 | 收到消息后 **24 小时** | 保存入站 `req_id` + 时间；超窗改走主动推送或失败回显 |
| 每会话发送频率 | 30 条/分钟、1000 条/小时 | 指令回复合并发送；通知做队列/限频；失败写审计 |
| 流式内容 | ≤ 20480 字节，10 分钟内 finish | 文本按字节截断；P1 只发 finish=true 单帧 |
| 主动推送前提 | 会话内用户先发过消息 | 通知优先用群机器人 webhook；否则需先让机器人进群并 @ 一次 |
| 长连接唯一性 | 每个 BotID 同时 1 条 | 启动时检测/记录；被踢后**不要自动抢回**，记录 `disconnected_event` 并停止重连 |
| 群聊消息类型 | 文本、图文混排（@ 机器人时） | 群内图片/文件/语音/视频入站不可用；`copysend` 图片在群聊无法复刻 |
| 外部群 | 不支持智能机器人/自建应用 | 只能服务内部群；对外客户需另选微信客服/公众号 |
| 机器人可见范围 | 企业内部；小团队可能仅创建者可用 | 真实企业账号验证后再承诺 |

## 4. 企业微信群机器人（消息推送 webhook，P1 通知通道）

### 4.1 能力与限制

- 在内部群添加「群机器人 / 消息推送」，拿到一个 webhook URL；向该 URL POST JSON 即可发消息。
- 支持 `text`、`markdown`、`markdown_v2`、`image`、`news`、`file`、`voice`、`template_card`。
- 图片：`{"msgtype":"image","image":{"base64":"...","md5":"..."}}`；base64 编码前 ≤ 2MB，支持 JPG/PNG。
- markdown `content` 最长 4096 字节（UTF-8）。
- **不能接收成员消息**，因此不能做 `pause/resume` 指令或群答疑；只能做通知。
- 每个机器人 **20 条/分钟**；只能内部群，不能加外部群。
- webhook URL 内含 key，属于敏感凭据：只能存 `safeStorage` / 环境变量，不得写日志、审计、README 或提交。

### 4.2 在本项目中的定位

- 作为 `Notifier` 的一个实现，复刻 QQ 的三条通知链路：定制订单、捞人、异常告警。
- 若同时配置了智能机器人和 webhook：
  - `WECOM_NOTIFY_TRANSPORT=auto`（默认）：优先用 webhook 发通知（不受「先交互」限制），否则用智能机器人主动推送；
  - `webhook`：只用 webhook；
  - `bot`：只用智能机器人主动推送。
- 图片通知：webhook 用 base64 + md5；智能机器人用上传 `media_id`。P1 先支持文本，图片转发放 P2（与 QQ 的图片转发能力对齐）。

## 5. 微信侧（公众号 / 微信客服 / 小程序 / 个人微信）

### 5.1 微信公众号（WeChat MP）

- 1 对 1 会话，**没有群聊**。
- 接收消息：微信服务器 POST XML 到公网 URL；5 秒内必须响应，否则断开并重试（共 3 次），推荐用 `msgid` 排重。
- 被动回复：在本次回调响应里返回 XML（文本/图片/图文/语音/视频/音乐），同样受 5 秒限制。
- 客服消息：用户与公众号产生特定动作后，可在 **48 小时内**调用客服接口，用户发消息场景通常 **5 条**额度；订阅号/未认证账号能力受限，具体以公众号后台权限为准。
- 需要公网 URL（常见 80/443）；测试号可降低门槛，但不能面向正式用户发布。
- 结论：适合做「微信侧 1 对 1 客服」而不是 QQ 群运营；若后续要做，建议作为独立通道 `service/wechat_mp/`，不要硬塞进群指令派发器。

### 5.2 微信客服（企业微信「微信客服」）

- 企业微信提供的对外客服能力，客户可在微信里咨询；会话是 1 对 1，不是群。
- 回调只通知「有新消息/事件」，开发者需调用 `sync_msg` 拉取消息（官方文档：可读取最近 3 天内的消息/事件）。
- 发送消息受会话有效期/规则限制（社区资料常提到 48 小时窗口；以官方文档为准）。
- 需要公网回调 URL，且涉及企业微信客服账号、接待人员、应用可见范围等配置。
- 结论：若目标是「服务微信个人客户」，这是比个人微信逆向更合规的路线，但工作量大于内部群机器人，放 P3。

### 5.3 微信小程序客服

- 1 对 1 客服会话；用户发消息后 48 小时内可调用客服消息接口，通常 5 条/次；需要小程序与公网消息推送配置。
- 不是群，也不是本项目当前形态；不在本期。

### 5.4 个人微信 / 个人微信群

- **没有官方 Bot API**。市面上常见方案是 iPad 协议、PC Hook、模拟客户端/网页协议，属于非官方逆向，存在封号、数据泄露、平台条款风险。
- 本项目明确不采用：不使用第三方逆向 QQ 协议，也不使用个人微信逆向/外挂方案。个人微信与个人微信群不做接入。

## 6. 与当前 QQ Bot 的能力映射

| QQ Bot 现有能力 | 企业微信对应能力 | 差距 / 处理 |
|---|---|---|
| WebSocket 网关收群 @ 消息 | 智能机器人长连接 `aibot_msg_callback` | 可直接对应；需处理 `req_id`、`msgid`、`chatid`、`userid`、`@` 前缀 |
| webhook 事件入口（Ed25519） | URL 回调（AES 加解密 + Token 签名） | 协议不同，P2 实现；P1 只做长连接 |
| 群指令 `pause/resume/status/reply/note/copysend/help` | 同一套指令解析与派发 | **复用** `core` 指令层；审计前缀、暂停原因、白名单配置按通道区分 |
| 管理员白名单 / 全员可用 | `WECOM_ADMIN_USER_IDS` / `WECOM_ALLOW_ALL_GROUP_MEMBERS` | 用实际 `from.userid`；加密 userid 对同一机器人稳定 |
| 被动回复（带 `msg_id`） | `aibot_respond_msg`（带 `req_id`） | 24h 窗口；P1 用 stream finish=true |
| 主动推送（定制/捞人/告警） | `aibot_send_msg`（markdown）或群机器人 webhook | 智能机器人要求先交互；webhook 无此限制但只发不收 |
| 图片转发 | webhook 图片 base64 / 智能机器人上传 media | P2；群聊入站图片不支持，`copysend` 图片在企微群无法完整复刻 |
| 自然语言指令（回显 + 二次确认） | 同一套 LLM 意图解析 | 复用；审计 `wecom.nl.*` |
| 群内 LLM 答疑（可带买家上下文） | 同一套 LLM 问答 | 复用；审计 `wecom.chat` |
| 消息去重 | `msgid` | 与 QQ `event_id` 同理 |
| 发送失败重试 ≤3 次 + 审计 | 同一约定 | 长连接回执超时/网络错误重试；4xx 不重试；审计 `wecom.send.*` |
| 鉴权 token 缓存 | 长连接 `BotID + Secret`，无 access_token | 无需 token 管理器；订阅失败/被踢需明确审计与重连策略 |

## 7. 推荐技术栈与架构

### 7.1 总体原则

1. **官方 API only**：企业微信智能机器人、群机器人 webhook、后续公众号/微信客服；不接个人微信、不逆向。
2. **通道适配层隔离**：`service/wecom/` 只依赖 `core/`、`session/`、`config`，不导入 `agent/`；通知/答疑/意图等跨层能力继续走 `core/` 协议 + 依赖注入。
3. **指令逻辑只写一份**：把现在 `service/qq/` 里的指令解析、白名单、去重、自然语言、群答疑、状态机联动抽到 `core/`，QQ 与企微用不同的 `ChannelProfile` 参数化，避免复制 776 行派发器。
4. **通知可组合**：管线仍只依赖 `core.notify.Notifier`；用 `CompositeNotifier` 把 QQ、企微 webhook、企微智能机器人组合起来，单通道失败不影响其他通道与主链路。
5. **配置只走环境变量**：后端新增 `WECOM_*` 环境变量；密钥（`WECOM_BOT_SECRET`、`WECOM_WEBHOOK_URL`）在桌面端用 `safeStorage` 加密，后端只读环境变量，不写 `.env`、不写日志。
6. **审计按通道分前缀**：QQ 保留 `qq.*`，企微新增 `wecom.*`；状态机暂停原因按通道区分（`wecom_command` 等），与 QQ 的 `qq_command` 并存。
7. **可测试性**：沿用 QQ 的做法，用本地假 WebSocket 网关 + 假客户端离线测试；真实企业账号只做最后联调。

### 7.2 后端结构（规划）

```
service/
├── core/
│   ├── channel.py          # [新增] 通道无关事件/附件/配置/适配器协议
│   ├── commands.py         # [新增] 指令解析（从 qq/commands.py 迁出，QQ 侧 re-export 兼容）
│   ├── dispatcher.py       # [新增] 通用 CommandDispatcher（从 qq/dispatcher.py 迁出，参数化）
│   ├── notify.py           # [修改] 通知协议 + CompositeNotifier + 共享格式化
│   └── ...
├── qq/
│   ├── commands.py         # [修改] 薄封装/re-export，保持现有导入与测试不变
│   ├── dispatcher.py       # [修改] 薄封装，绑定 QQ ChannelProfile
│   ├── events.py           # [修改] 解析为 core.channel.ChannelEvent
│   ├── ingest.py           # [修改] 使用通用派发器/回复发送
│   └── ...
├── wecom/                  # [新增] 企业微信适配层
│   ├── __init__.py
│   ├── models.py           # Pydantic 帧/状态/发送结果
│   ├── protocol.py         # 帧编解码、req_id、常量、@ 前缀处理、字节截断
│   ├── events.py           # aibot_msg_callback / aibot_event_callback → ChannelEvent
│   ├── gateway.py          # WebSocket 连接、订阅、心跳、重连、被踢处理
│   ├── client.py           # 被动回复/主动推送/媒体上传（复用 gateway 连接）
│   ├── worker.py           # gateway 事件 → ingest，单条失败隔离
│   ├── ingest.py           # 目标群过滤、去重、调用 dispatcher、发送回复
│   ├── notify.py           # 智能机器人主动推送 + 群机器人 webhook 通知
│   ├── runtime.py          # 装配与生命周期
│   └── ...
├── config.py               # [修改] WECOM_* 字段与启动校验
├── main.py                 # [修改] 构建/关闭 wecom runtime、status 路由、healthz、notifier 组合
├── scripts/wecom_check.py  # [新增] 长连接自检/拿 chatid/userid/发测试消息
└── tests/test_wecom_*.py   # [新增] 协议/网关/派发/通知/配置/管线
```

> 具体每个文件写什么、依赖顺序、验收点见 [`wecom-implementation-plan.md`](wecom-implementation-plan.md)。

### 7.3 桌面端结构（已实现）

- `desktop/src/shared/config.ts`：新增 `wecom*` 配置字段、`SecretStatus` 增加企微密钥状态。
- `desktop/src/shared/api.ts`：新增 `WecomStatusResponse`（与后端 `/api/wecom/status` 对齐）。
- `desktop/src/main/configStore.ts`：敏感字段（`wecomBotSecret`、`wecomWebhookUrl`、`wecomCallbackToken`、`wecomCallbackEncodingAesKey`）走 `safeStorage`；`toBackendEnv` 注入 `WECOM_*`；`toSecretStatus` 返回是否已配置；字段校验。
- `desktop/src/renderer/components/WecomSettingsForm.tsx`（新增）：企业微信 Bot 配置表单，避免继续膨胀 `SettingsPage.tsx`。
- `desktop/src/renderer/pages/SettingsPage.tsx`：新增「企业微信 Bot 配置」Tab，接入状态查询。
- `desktop/src/renderer/api/settings.ts`：新增 `getWecomStatus`。
- 测试：`configStore.test.ts`、`SettingsPage.test.tsx`（或新组件测试）覆盖密钥不落明文、环境变量注入、状态渲染、保存/重启流程。
- 交互约定与 QQ 一致：密钥 `type="password"`、留空不修改、只显示「已配置/未配置」；webhook URL 也是密钥，不能回显明文。

### 7.4 通道抽象草案

```python
@dataclass(frozen=True, slots=True)
class ChannelAttachment:
    url: str
    width: int = 0
    height: int = 0
    content_type: str = ""
    aes_key: str = ""

@dataclass(frozen=True, slots=True)
class ChannelEvent:
    channel: str                 # "qq" | "wecom"
    event_id: str                # QQ event id / WeCom msgid
    conversation_id: str         # QQ group_openid / WeCom chatid
    sender_id: str               # QQ member_openid / WeCom from.userid
    text: str
    attachments: tuple[ChannelAttachment, ...] = ()
    is_group: bool = True
    reply_token: str = ""        # QQ msg_id / WeCom req_id
    raw_type: str = ""
```

`ChannelProfile` 至少包含：`name`、`admin_ids`、`allow_all_members`、`audit_prefix`、`actor_prefix`、`pause_reason_prefix`、`display_name`。现有 QQ 行为必须保持不变：`qq.command`、`qq.command.denied`、`qq.nl.*`、`qq.chat`、`qq_command` 等。

### 7.5 配置草案（P1）

> 以下均为**规划字段**，代码落地前不生效。命名尽量与 QQ 对称。

| 环境变量 | 必填 | 说明 |
|---|---|---|
| `WECOM_BOT_ID` | 智能机器人必填 | 智能机器人 BotID |
| `WECOM_BOT_SECRET` | 智能机器人必填 | 长连接 Secret，敏感；只从环境变量读 |
| `WECOM_TARGET_CHAT_ID` | 智能机器人必填 | 目标内部群 `chatid`（接收通知、发送指令的群） |
| `WECOM_ADMIN_USER_IDS` | 建议 | 允许指令的成员 `userid`，逗号分隔；留空 = 拒绝指令 |
| `WECOM_ALLOW_ALL_GROUP_MEMBERS` | 否 | `true` 时群内任意成员 @ 机器人可用（仅建议内部群） |
| `WECOM_WS_ENABLED` | 否 | 默认 `true`；P1 只支持长连接；URL 回调 P2 |
| `WECOM_WS_URL` | 否 | 默认 `wss://openws.work.weixin.qq.com` |
| `WECOM_WEBHOOK_URL` | 否 | 群机器人 webhook；敏感，含 key；配置后可只做通知 |
| `WECOM_NOTIFY_TRANSPORT` | 否 | `auto`（默认，webhook 优先）/ `webhook` / `bot` |
| `WECOM_MAX_SEND_ATTEMPTS` | 否 | 默认 3，硬上限 3 |
| `WECOM_SEND_TIMEOUT_SECONDS` | 否 | 默认 10s |
| `WECOM_NOTIFY_TEXT_LIMIT` | 否 | 单条通知最大字符数，默认 4000（保守，实际按字节截断） |
| `WECOM_NL_ENABLED` / `WECOM_NL_CONFIRM_TTL_SECONDS` | 否 | 自然语言指令，默认关闭；TTL 默认 120s |
| `WECOM_CHAT_ENABLED` / `WECOM_CHAT_MAX_CHARS` / `WECOM_CHAT_MIN_INTERVAL_SECONDS` / `WECOM_CHAT_GROUP_PER_MINUTE` / `WECOM_CHAT_CONTEXT_ENABLED` | 否 | 群内 LLM 答疑，默认关闭；与 QQ 同义 |
| `WECOM_WS_HEARTBEAT_SECONDS` | 否 | 默认 30s（协议建议） |
| `WECOM_REPLY_WINDOW_SECONDS` | 否 | 默认 86400（平台 24h），仅用于本地判断 |

**启动校验规则（规划）**：

- `WECOM_BOT_ID` / `WECOM_BOT_SECRET` / `WECOM_TARGET_CHAT_ID`：三项全空 = 智能机器人关闭；只填一部分 = 启动失败（`ConfigError`，不做静默降级）。
- `WECOM_WEBHOOK_URL` 可以单独配置：此时只有通知，没有指令/答疑；启动正常。
- 智能机器人已配置但 `WECOM_WS_ENABLED=false`：P1 没有其他事件入口，启动失败并提示「URL 回调模式待实现」；P2 后再允许 false + 回调。
- 所有 Secret / webhook URL 不得写入日志、审计、`config.json` 明文或 `.env`（桌面端场景）。

### 7.6 审计事件草案

| 事件 | 触发 |
|---|---|
| `wecom.ws.connected` / `wecom.ws.subscribed` / `wecom.ws.heartbeat_missed` | 连接生命周期 |
| `wecom.ws.closed` / `wecom.ws.reconnect` / `wecom.ws.error` | 断线/重连/异常 |
| `wecom.ws.disconnected` | 被新连接踢下线（`disconnected_event`），停止重连 |
| `wecom.ws.event_error` | 单条事件处理失败 |
| `wecom.event.ignored` | 非目标群 / 单聊 / 不支持的事件 / 非本 BotID |
| `wecom.command` / `wecom.command.denied` / `wecom.command.invalid` / `wecom.command.failed` / `wecom.command.duplicate` | 指令生命周期（与 QQ 对称） |
| `wecom.nl.proposed` / `wecom.nl.confirmed` / `wecom.nl.cancelled` / `wecom.nl.none` / `wecom.nl.failed` | 自然语言指令 |
| `wecom.chat` / `wecom.copysend` | 群答疑 / 原样转发 |
| `wecom.send` / `wecom.send.image` / `wecom.send.failed` | 发送结果（含 `req_id`/`chatid`/`attempts`，不含 Secret） |
| `wecom.notify` / `wecom.notify.image` | 通知结果 |
| `wecom.media.upload` / `wecom.media.failed` | 媒体上传 |
| `wecom.webhook.validation` / `wecom.webhook.signature_denied` | P2 URL 回调 |

### 7.7 接口草案（规划，P1 仅 status）

- `GET /api/wecom/status`（P1）：
  - `configured`、`bot_configured`、`webhook_configured`、`target_chat_configured`、`admin_count`、`commands_ready`、`ws_enabled`、`ws_connected`、`last_ws_event_at`、`last_ws_error`、`notify_transport`、`transport`。
  - 不返回 `BotID` 明文（可返回掩码）、绝不返回 Secret / webhook URL。
- `POST /api/wecom/events`（P2）：URL 回调入口，需 Token 签名 + AES 解密；P1 不实现，前端不得调用。
- `POST /api/wecom/test`（P2 可选）：连接测试；P1 不实现，避免新连接把现有连接踢下线。
- `GET /healthz`：新增 `wecom_configured`（P1）。

## 8. 分阶段路线

### P0（已完成：调研与文档）

- 新建分支 `feat/wecom-wechat-bot`。
- 编写技术调研 [`wecom-integration-design.md`](wecom-integration-design.md) 与文件级任务清单 [`wecom-implementation-plan.md`](wecom-implementation-plan.md)。
- 在 README、AGENTS 与专题文档中明确标注「规划 / 未实现」并给出后续落点。
- 不改业务代码、不加依赖、不声称已接入。

### P1：企业微信智能机器人 + 群机器人通知

- `core` 通道抽象与共享指令派发，QQ 行为零回归。
- `service/wecom/` 长连接、入站解析、去重、目标群过滤、指令回复。
- 复用现有 6 条指令、自然语言、群答疑；管理员白名单、限频、审计。
- 企业微信群机器人 webhook 通知；智能机器人主动推送通知（可选/兜底）。
- 配置、启动校验、`/api/wecom/status`、桌面端设置 Tab。
- `wecom_check.py` 自检脚本。
- 测试：本地假 WS 网关离线覆盖；真实企业群联调（需管理员）。

### P2：媒体与 URL 回调

- 图片通知（webhook base64 + md5；智能机器人上传 `media_id`）。
- 单聊图片/文件入站解密（AES-256-CBC，按官方文档）。
- URL 回调模式（Token 签名 + AES 加解密 + 回调 URL 验证 + 流式刷新轮询）。
- 单聊指令/图片 copysend（如业务需要）。
- 真实环境验证群内消息类型限制与频率限制。

### P3（可选）：微信侧 1 对 1

- 微信客服（企业微信）或微信公众号（服务号）独立适配层；`service/wechat_mp/` 或 `service/wecom_kf/`。
- 不进入群指令派发器；单独定义 1 对 1 会话/回复窗口/客服消息能力。
- 个人微信、个人微信群永久不做。

## 9. 风险与合规

1. **平台形态风险**：外部群不支持智能机器人；个人微信无官方 API。不要把「接入企微」宣传成「接入微信个人群」。
2. **连接唯一性**：同一 BotID 只能一条长连接；桌面端与开发环境同时连会互相踢下线。文档与 UI 需提示「同一机器人同一时间只接入一处」。
3. **主动推送前提**：智能机器人通知要求该会话先有用户消息；群机器人 webhook 不受此限，但只能内部群且只能发。
4. **回复窗口与限频**：24h 窗口、30 条/分钟、1000 条/小时、webhook 20 条/分钟；超限要审计并降级/排队，不能静默丢弃。
5. **群内媒体限制**：群聊只收文本/图文混排；图片/文件等仅单聊。QQ 的图片 `copysend` 在企微群无法完整复刻，需在文档中明示。
6. **消息内容**：企微 markdown 渲染与 QQ 纯文本不同；通知模板需做转义/截断，避免把 `@所有人` 等敏感内容误发。平台是否支持 `@all` 需验证，默认不生成。
7. **密钥管理**：`WECOM_BOT_SECRET`、`WECOM_WEBHOOK_URL` 都是敏感信息；webhook URL 含 key。不得入库、入日志、入审计、入 `config.json` 明文。
8. **合规与隐私**：群答疑带买家上下文时沿用 QQ 的脱敏与只读规则；不要把客户手机号、地址、订单隐私发到企微群。
9. **平台变更**：企微智能机器人协议/限制在 2026 年仍在演进（例如流式超时、消息类型、外部群政策）。接入前复核官方文档，保留本地假网关测试以便快速适配。
10. **不做个人微信逆向**：不使用 iPad 协议、PC Hook、模拟客户端等非官方方案。

## 10. 待真实环境验证清单

- [ ] 企业超级管理员创建 API 模式智能机器人，选择长连接，拿到 `BotID` / `Secret`。
- [ ] 把机器人拉入内部群，@ 机器人发 `/help`，从审计/自检脚本拿到真实 `chatid` 与发送者 `userid`。
- [ ] 确认 `from.userid` 是否为明文；白名单能否稳定匹配。
- [ ] 确认群聊 @ 消息的 `text.content` 里 @ 前缀的实际格式，验证去掉前缀后指令仍可解析。
- [ ] 验证 `aibot_respond_msg` 流式 `finish=true` 单帧在客户端显示正常、markdown 渲染符合预期。
- [ ] 验证 `aibot_send_msg` 往目标群主动推送是否需要该群先 @ 过；失败时错误码与提示。
- [ ] 验证 24h 回复窗口、30 条/分钟、1000 条/小时的真实报错与限流行为。
- [ ] 验证群内能否收到图片/文件（官方文档说仅单聊；以真实测试为准）。
- [ ] 验证群机器人 webhook 的 markdown 4096 字节、图片 2MB、20 条/分钟限制。
- [ ] 验证同一 BotID 第二处长连接时旧连接的 `disconnected_event` 与 UI 提示。
- [ ] 验证桌面端 `safeStorage` 保存/重启后注入 `WECOM_*`，日志/审计无 Secret。
- [ ] 验证打包后的 `backend.exe` 能加载 `service/wecom/` 并正常启动。

## 11. 参考来源

> 以下为调研时访问的公开页面；官方页面可能更新，落地前复核。

### 企业微信官方

- 智能机器人长连接：<https://developer.work.weixin.qq.com/document/path/101463>
- 智能机器人概述 / 连接方式：<https://developer.work.weixin.qq.com/document/path/101039>
- 接收消息（长连接）：<https://developer.work.weixin.qq.com/document/path/101834>
- 接收消息（URL 回调）：<https://developer.work.weixin.qq.com/document/path/101842>
- 回复消息：<https://developer.work.weixin.qq.com/document/path/101836>
- 主动推送消息：<https://developer.work.weixin.qq.com/document/path/101837>
- 被动回复消息（URL 回调）：<https://developer.work.weixin.qq.com/document/path/101844>
- 智能机器人接收消息（旧路径）：<https://developer.work.weixin.qq.com/document/path/100719>
- 消息推送（原群机器人）：<https://developer.work.weixin.qq.com/document/path/91770>
- 群机器人消息发送频率限制：<https://developer.work.weixin.qq.com/document/path/99110>
- 微信客服接收消息/事件（服务商代开发）：<https://developer.work.weixin.qq.com/document/path/96426>
- 智能机器人主动回复消息：<https://developer.work.weixin.qq.com/document/path/101138>
- 官方 Node SDK（协议参考）：<https://github.com/WecomTeam/aibot-node-sdk>

### 微信官方

- 公众号接收普通消息：<https://developers.weixin.qq.com/doc/subscription/guide/product/message/Receiving_standard_messages.html>
- 公众号被动回复用户消息（5 秒限制）：<https://developers.weixin.qq.com/doc/subscription/guide/product/message/Passive_user_reply_message.html>
- 公众号客服消息介绍（48 小时 / 条数）：<https://developers.weixin.qq.com/doc/subscription/guide/product/kf/intro.html>
- 公众号发送客服消息：<https://developers.weixin.qq.com/doc/subscription/api/customer/message/api_sendcustommessage>
- 小程序客服消息使用指南：<https://developers.weixin.qq.com/miniprogram/introduction/custom.html>

### 社区 / 第三方协议整理（仅作交叉验证，以官方为准）

- 企业微信社区：群机器人不支持接收成员消息 / 智能机器人是官方路径：<https://developer.work.weixin.qq.com/community/question/detail?content_id=16822979298793752201>
- 企业微信社区：外部群不支持智能机器人：<https://developer.work.weixin.qq.com/community/question/detail?content_id=16844140633146929375>
- 企业微信社区：API 模式需超级管理员创建：<https://developer.work.weixin.qq.com/community/question/detail?content_id=16774250850202836145>
- 企业微信社区：小团队智能机器人仅创建者可用：<https://developer.work.weixin.qq.com/community/question/detail?content_id=16892039803527519017>
- 企业微信社区：智能机器人主动推送需先交互：<https://developer.work.weixin.qq.com/community/question/detail?content_id=16898202570960088301>
- 企业微信社区：群聊图片/文件仅单聊：<https://developer.work.weixin.qq.com/community/question/detail?content_id=16925669092255897348>
- 企业微信社区：群机器人 20 条/分钟：<https://developer.work.weixin.qq.com/community/question/detail?content_id=16706728414289964967>
- 第三方协议笔记（长连接细节/媒体上传限制）：<https://github.com/openakita/openakita/blob/5f5b38da728274f0fd06461a481851be7c0bca6a/docs/WEWORK_WS_IM_NOTES.md>
- 第三方协议整理（长连接 vs 回调、回复窗口）：<https://github.com/lobehub/lobehub/blob/ce641c2fbedbb00ed615068fdc06e5a6c04a56b5/apps/server/src/services/bot/platforms/wecom/protocol-spec.md>
- 个人微信无官方 Bot API（第三方文章，仅说明生态现状）：<https://cloud.tencent.cn/developer/article/2655902>

## 12. 术语

| 术语 | 含义 |
|---|---|
| 智能机器人 | 企业微信管理后台创建、支持 API 模式（长连接/URL 回调）的机器人，可进内部群 |
| 群机器人 / 消息推送 | 群内添加的 webhook 机器人，只能向群发送消息 |
| 自建应用 | 企业微信内部应用，可发应用消息/接收成员发给应用的消息，不等于群机器人 |
| 微信客服 | 企业微信提供的对外微信客户 1 对 1 客服会话 |
| 公众号 | 微信公众平台账号，1 对 1 会话，不是群 |
| `chatid` | 企业微信会话 ID（群聊时用于主动推送/回复） |
| `userid` | 企业微信成员 ID；可能是明文或加密后的值，对同一机器人稳定 |
| `req_id` | 智能机器人帧关联 ID；被动回复必须透传入站值 |
| `msgid` | 入站消息唯一 ID，用于去重 |
| `BotID` / `Secret` | 智能机器人长连接凭据 |
| `Token` / `EncodingAESKey` | 智能机器人 URL 回调的签名/加密凭据（P2） |
| `media_id` | 上传临时素材后的媒体标识（约 3 天有效） |
| `aibot_respond_msg` | 被动回复命令 |
| `aibot_send_msg` | 主动推送命令 |
| `disconnected_event` | 长连接被新连接踢下线的服务端事件 |
