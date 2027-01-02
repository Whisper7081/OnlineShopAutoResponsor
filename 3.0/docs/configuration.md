# 配置与密钥

## 配置流向

桌面版由 Electron 主进程管理配置：普通设置写入 `userData/config.json`，敏感设置经 `safeStorage` 加密；启动 Python 后端时主进程把解密后的敏感值和普通配置作为环境变量注入。后端只读环境变量，不读取桌面端 `config.json`。渲染进程通过带 session token 校验的 preload API 读写设置。

本地 CLI 开发可使用 `service/.env.example` 创建本机 `.env`。`.env` 不得提交，自动化代理不得修改 `.env`。配置具体解析和默认值以 `service/config.py`、桌面端共享类型和实际运行行为为准；下表用于说明主要配置分组，不替代实现。

## 敏感配置

| 数据 | 桌面保存 | 后端变量/用途 |
|---|---|---|
| 闲鱼 Cookie | 系统钥匙串 | 桌面扫码后由主进程提交，后端在线校验并保存刷新后的凭据；长值自动分片到 Windows 凭据管理器，不写 .env 或普通配置 |
| LLM API Key | `safeStorage` | `LLM_API_KEY`，单供应商模式 |
| 多供应商 API Key | `safeStorage`（按 `api_key_env` 分别加密） | 与 `LLM_PROVIDERS_JSON` 中声明的 `api_key_env` 同名环境变量 |
| QQ Bot Secret | `safeStorage` | `QQ_BOT_SECRET` |
| 企业微信 Bot Secret | `safeStorage` | `WECOM_BOT_SECRET`；仅后端读取，不写审计 |
| 企业微信 URL 回调 Token / EncodingAESKey | `safeStorage` | `WECOM_CALLBACK_TOKEN` / `WECOM_CALLBACK_ENCODING_AES_KEY`；仅后端读取，不写审计 |
| 企业微信群机器人 webhook URL | `safeStorage` | `WECOM_WEBHOOK_URL`；仅后端读取，不写审计 |
| 个人微信发送白名单与会话 / 指令管理员 sender ID | `safeStorage` | `WECHAT_NOTIFY_TARGETS` / `WECHAT_ADMIN_USER_IDS`；仅后端读取，不写入明文配置、日志或审计 |
| 设置管理密码、找回密码问题与答案哈希、受信任设备标记、锁定状态 | 主进程 `safeStorage` 加密存储；密码与找回答案只存不可逆哈希，受信任标记与锁定次数仅本机 | 不传入后端 |

密钥不得回显，不得写日志、审计、明文 `config.json` 或提交内容。有关设置密码门、IPC token 与 renderer 禁区见[桌面端开发约定](desktop-development.md)。

## 本地 HTTP API 鉴权

后端默认开启本地 HTTP API 鉴权：除 `/healthz`、`/docs`、`/openapi.json`、`/redoc` 与各平台带自身签名的回调入口（`/api/qq/events`、`/api/wecom/events`）外，所有 `/api/*` 请求必须携带 `X-API-Token: <token>` 或 `Authorization: Bearer <token>`，并校验 `Host`/`Origin` 为允许的本机来源。

| 变量 | 默认 | 说明 |
|---|---|---|
| `LOCAL_API_AUTH_ENABLED` | `true` | 本地 API token 鉴权开关；仅本机开发/测试可显式设为 `false` |
| `LOCAL_API_TOKEN` | 空 | 本地 API token；桌面端由 Electron 主进程每次启动随机生成并注入，独立启动后端时必须手动设置，开启鉴权但为空时启动失败 |
| `LOCAL_API_ALLOWED_HOSTS` | `127.0.0.1,localhost,::1` | 允许的 Host 与 http(s) Origin 主机名，逗号分隔 |

桌面端打包态由 `app://` 协议代理在后端请求上自动附加 token；开发态（存在 `ELECTRON_RENDERER_URL`）由主进程对后端传入 `LOCAL_API_AUTH_ENABLED=false`，不修改 Vite 构建配置。渲染进程始终拿不到 token。

## 主要环境变量

### LLM

| 变量 | 用途 | 状态 |
|---|---|---|
| `LLM_API_KEY` | 单供应商 API 密钥 | 已支持 |
| `LLM_BASE_URL` | OpenAI 兼容 API 地址 | 已支持 |
| `LLM_MODEL` | 模型名，默认 `deepseek-flash` | 已支持 |
| `LLM_TIMEOUT_SECONDS` / `LLM_EXTRA_BODY` | 超时和供应商附加请求字段 | 已支持 |
| `LLM_PROVIDERS_JSON` / `LLM_PROVIDER` | 多供应商配置与激活供应商 | 后端支持；桌面端已支持按 `api_key_env` 分别保存并注入各家密钥 |

### 通道与会话

| 变量 | 用途 | 状态 |
|---|---|---|
| `XIANYU_BACKEND` | `mock` 或 `pyxianyu` | 已支持；默认 mock |
| `SESSION_BACKEND` / `REDIS_URL` | 内存或 Redis 会话存储 | 已支持 |
| `SESSION_HISTORY_LIMIT` | 会话历史长度 | 已支持 |
| `QQ_BOT_APPID` / `QQ_BOT_SECRET` | QQ 官方 Bot 凭据 | 已支持；相关项需按代码校验完整配置 |
| `QQ_TARGET_GROUP_OPENID` | QQ 目标群 | 已支持 |
| `QQ_ADMIN_USER_IDS` / `QQ_ALLOW_ALL_GROUP_MEMBERS` | QQ 指令授权 | 已支持；`QQ_ALLOW_ALL_GROUP_MEMBERS` 默认 `false`，只允许白名单管理员 |
| `QQ_VALIDATION_TOKEN` / `QQ_WEBHOOK_MAX_SKEW_SECONDS` | QQ webhook `op=13` 地址校验令牌与事件时间戳最大偏差 | 已支持；`QQ_VALIDATION_TOKEN` 为空时拒绝 op=13，默认偏差 300 秒 |
| `QQ_WS_ENABLED` / `QQ_WS_URL` / `QQ_WS_INTENTS` | QQ WebSocket 事件接入 | 已支持 |
| `QQ_NL_*` / `QQ_CHAT_*` | QQ 自然语言指令与群答疑 | 已支持，`QQ_NL_ENABLED` 默认开启，`QQ_CHAT_ENABLED` 默认关闭 |
| `WECOM_BOT_ID` / `WECOM_BOT_SECRET` / `WECOM_TARGET_CHAT_ID` | 企业微信智能机器人长连接凭据与目标群 | 已支持；三项半配置会启动失败 |
| `WECOM_ADMIN_USER_IDS` / `WECOM_ALLOW_ALL_GROUP_MEMBERS` | 企业微信指令授权 | 已支持；默认只允许白名单 |
| `WECOM_WS_ENABLED` / `WECOM_WS_URL` / `WECOM_WS_HEARTBEAT_SECONDS` | 企业微信官方 WebSocket 接入与心跳 | 已支持 |
| `WECOM_CALLBACK_TOKEN` / `WECOM_CALLBACK_ENCODING_AES_KEY` / `WECOM_CALLBACK_RECEIVE_ID` | 企业微信 URL 回调签名与 AES-256-CBC 加解密 | 已支持；需同时配置 `WECOM_TARGET_CHAT_ID` |
| `WECOM_WEBHOOK_URL` / `WECOM_NOTIFY_TRANSPORT` | 告警通知 webhook 或智能机器人主动推送 | 已支持；仅 webhook 时不启用指令接入 |
| `WECOM_NL_*` / `WECOM_CHAT_*` | 自然语言指令与群答疑 | 已支持，`WECOM_NL_ENABLED` 默认开启，`WECOM_CHAT_ENABLED` 默认关闭 |
| `WECHAT_NL_ENABLED` / `WECHAT_NL_CONFIRM_TTL_SECONDS` | 个人微信群自然语言指令 | 新增；默认开启 / 确认有效期 120 秒 |
| `WECHAT_NOTIFY_TARGETS` | 发送白名单与会话（`room:` / `contact:`） | 已支持；留空表示个人微信关闭 |
| `WECHAT_NOTIFY_TARGETS` | 个人微信发送白名单与允许会话，逗号分隔的 `room:<群>` / `contact:<联系人>` | 已支持；至少一个目标，发送前客户端硬校验、入站只接受白名单会话，标识不回显到日志 |
| `WECHAT_NOTIFY_TEXT_LIMIT` | 通知文本上限 | 已支持；默认 2000 |
| `WECHAT_ADMIN_USER_IDS` / `WECHAT_ALLOW_ALL_MEMBERS` | 个人微信指令授权 | 已支持；`WECHAT_ADMIN_USER_IDS` 为 sender ID 白名单，默认空时拒绝所有指令 |
| `WECHAT_PC_*` | 本机微信 4.x 客户端的发送风控、拟人节奏与入站轮询 | 见[风控说明](wechat-pc-risk-control.md) |
| `WECHAT_PC_VERIFY` | PC 模式发送后是否用数据库回读校验 | 新增；默认 `true` |
| `WECHAT_PC_MIN_INTERVAL_SECONDS` / `WECHAT_PC_MAX_PER_MINUTE` / `WECHAT_PC_MAX_PER_DAY` | PC 模式发送频率熔断阈值（非平台配额） | 新增；默认 10s / 10 条每分钟 / 200 条每天 |
| `WECHAT_PC_DEDUPE_SECONDS` / `WECHAT_PC_QUIET_HOURS` | 重复内容去重窗口、静默时段 | 新增；默认 600s / `23:00-08:00`（空串关闭） |
| `WECHAT_PC_BREAKER_FAILURES` / `WECHAT_PC_BREAKER_COOLDOWN_SECONDS` | 连续失败熔断阈值与冷却 | 新增；默认 3 次 / 900s |
| `WECHAT_PC_HUMAN_PACING` / `WECHAT_PC_BASE_DELAY_SECONDS` / `WECHAT_PC_PER_CHAR_SECONDS` / `WECHAT_PC_MAX_DELAY_SECONDS` / `WECHAT_PC_JITTER_RATIO` | 拟人化发送节奏 | 新增；默认开启，8s 基础 + 0.5s/字（≈120 字/分钟）+ ±30%，上限 90s |
| `WECHAT_PC_LONG_PAUSE_PROBABILITY` / `WECHAT_PC_LONG_PAUSE_SECONDS` | 偶发长停顿 | 新增；默认 15% 概率 +45s |
| `WECHAT_PC_ACTIVE_HOURS` / `WECHAT_PC_SKIP_PROBABILITY` | 活跃时段与主动漏看概率 | 新增；默认 `09:00-12:00,13:30-18:00,19:30-22:00` / `0` |
| `REPLY_REPORT_WINDOW_SECONDS` | 跨渠道回复汇报的聚合窗口（秒） | 新增；默认 `60`，`0` = 逐条汇报 |

### 学习、限流与监控

| 变量 | 用途 | 状态 |
|---|---|---|
| `LEARNING_ENABLED` / `LEARNING_DATA_DIR` | 学习功能与本地数据目录 | 已支持 |
| `DAILY_SUMMARY_AT` | 每日总结时间，本地 `HH:MM` | 已支持，默认 `23:30` |
| `AUTO_REPLY_RATE_LIMIT_PER_MINUTE` | 自动回复限速 | 已支持，默认 `0`（不限制） |
| `HUMANLIKE_TYPING_ENABLED` / `HUMANLIKE_*` | 模拟打字等待时间 | 已支持 |
| `DASHBOARD_ENABLED` / `DASHBOARD_URL` / `DASHBOARD_TIMEOUT_SECONDS` / `DASHBOARD_HEADLESS` | P3 看板只读抓取 | 已支持，默认关闭、标记 experimental |
| `XIANYU_COOKIE_TTL_HOURS` | UI 对登录态有效期的估计参数 | 已支持；不是平台权威过期时间 |
| `ITEMS_DATA_DIR` / `AUDIT_LOG_PATH` / `REPLY_RULES_PATH` | 开发/运行数据路径 | 已支持 |

## 企业微信

企业微信后端已接入官方智能机器人长连接。群消息只处理 `WECOM_TARGET_CHAT_ID` 指定的内部群，并经过 `WECOM_ADMIN_USER_IDS` 白名单和共享指令派发器；重复 `msgid` 会被丢弃。

配置三项 `WECOM_BOT_ID`、`WECOM_BOT_SECRET`、`WECOM_TARGET_CHAT_ID` 后启用长连接。只配置 `WECOM_WEBHOOK_URL` 时，仅启用告警/捞人/定制通知。服务启动后可通过 `GET /api/wecom/status` 查看配置和 WebSocket 状态。

首次接入可在 `service/` 目录运行 `uv run python scripts/wecom_check.py` 检查配置；使用 `--watch 60` 等待目标群消息，使用 `--send "自检"` 向目标群发送测试消息。

字段默认值、启动校验建议与平台限制见[企业微信技术调研](wecom-integration-design.md)。实现任务见[企微实施清单](wecom-implementation-plan.md)。

## 个人微信

个人微信已改为接本机微信 4.x 客户端（`service/wechat_pc/`），网页版桥接已删除。配置 `WECHAT_NOTIFY_TARGETS` 后启用；只配管理员不配目标会在启动时报 `ConfigError`。目标支持 `room:<群名或 ID>`、`contact:<昵称、别名或 ID>`，`group:` 是 `room:` 的别名。

后端向白名单会话发送捞人 / 定制订单 / 告警通知，并通过本地库轮询接收群内文本消息，交给共享指令派发器（显式指令或自然语言）。`GET /api/wechat/status` 返回客户端登录/就绪、目标数量、指令就绪状态与脱敏错误；`/healthz.wechat_configured` 表示是否启用。没有 `/api/wechat/events` 和 `/api/wechat/logout`——入站在进程内完成，登录态由用户自己的微信客户端管理。

桌面端「系统设置 → 个人微信配置」只剩发送白名单、管理员、全员开关与通知长度；没有桥接地址、口令、启动桥接或扫码登录。详细配置与边界见[个人微信接入说明](wechat-personal.md)。

## 本地数据

学习数据默认位于 `service/data/learning/`，商品资料默认位于 `service/data/items/`；打包桌面版会把数据放到应用用户数据目录。运行数据不应加入版本控制。
