# 配置与密钥

## 配置流向

桌面版由 Electron 主进程管理配置：普通设置写入 `userData/config.json`，敏感设置经 `safeStorage` 加密；启动 Python 后端时主进程把解密后的敏感值和普通配置作为环境变量注入。后端只读环境变量，不读取桌面端 `config.json`。渲染进程通过带 session token 校验的 preload API 读写设置。

本地 CLI 开发可使用 `service/.env.example` 创建本机 `.env`。`.env` 不得提交，自动化代理不得修改 `.env`。配置具体解析和默认值以 `service/config.py`、桌面端共享类型和实际运行行为为准；下表用于说明主要配置分组，不替代实现。

## 敏感配置

| 数据 | 桌面保存 | 后端变量/用途 |
|---|---|---|
| 闲鱼 Cookie | 系统钥匙串 | 由闲鱼登录流程加载；不写 `.env` 或普通配置 |
| LLM API Key | `safeStorage` | `LLM_API_KEY`，单供应商模式 |
| 多供应商 API Key | `safeStorage`（按 `api_key_env` 分别加密） | 与 `LLM_PROVIDERS_JSON` 中声明的 `api_key_env` 同名环境变量 |
| QQ Bot Secret | `safeStorage` | `QQ_BOT_SECRET` |
| 企业微信 Bot Secret | `safeStorage` | `WECOM_BOT_SECRET`；仅后端读取，不写审计 |
| 企业微信 URL 回调 Token / EncodingAESKey | `safeStorage` | `WECOM_CALLBACK_TOKEN` / `WECOM_CALLBACK_ENCODING_AES_KEY`；仅后端读取，不写审计 |
| 企业微信群机器人 webhook URL | `safeStorage` | `WECOM_WEBHOOK_URL`；仅后端读取，不写审计 |
| 个人微信桥接口令 / 发送白名单与会话 / 指令管理员 sender ID | `safeStorage` | `WECHAT_BRIDGE_TOKEN` / `WECHAT_NOTIFY_TARGETS` / `WECHAT_ADMIN_USER_IDS`；仅后端读取，不写入明文配置、日志或审计 |
| 设置管理密码 | 主进程安全存储其哈希/验证材料 | 不传入后端 |

密钥不得回显，不得写日志、审计、明文 `config.json` 或提交内容。有关设置密码门、IPC token 与 renderer 禁区见[桌面端开发约定](desktop-development.md)。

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
| `QQ_ADMIN_USER_IDS` / `QQ_ALLOW_ALL_GROUP_MEMBERS` | QQ 指令授权 | 已支持 |
| `QQ_WS_ENABLED` / `QQ_WS_URL` / `QQ_WS_INTENTS` | QQ WebSocket 事件接入 | 已支持 |
| `QQ_NL_*` / `QQ_CHAT_*` | QQ 自然语言指令与群答疑 | 已支持，功能开关默认关闭 |
| `WECOM_BOT_ID` / `WECOM_BOT_SECRET` / `WECOM_TARGET_CHAT_ID` | 企业微信智能机器人长连接凭据与目标群 | 已支持；三项半配置会启动失败 |
| `WECOM_ADMIN_USER_IDS` / `WECOM_ALLOW_ALL_GROUP_MEMBERS` | 企业微信指令授权 | 已支持；默认只允许白名单 |
| `WECOM_WS_ENABLED` / `WECOM_WS_URL` / `WECOM_WS_HEARTBEAT_SECONDS` | 企业微信官方 WebSocket 接入与心跳 | 已支持 |
| `WECOM_CALLBACK_TOKEN` / `WECOM_CALLBACK_ENCODING_AES_KEY` / `WECOM_CALLBACK_RECEIVE_ID` | 企业微信 URL 回调签名与 AES-256-CBC 加解密 | 已支持；需同时配置 `WECOM_TARGET_CHAT_ID` |
| `WECOM_WEBHOOK_URL` / `WECOM_NOTIFY_TRANSPORT` | 告警通知 webhook 或智能机器人主动推送 | 已支持；仅 webhook 时不启用指令接入 |
| `WECOM_NL_*` / `WECOM_CHAT_*` | 自然语言指令与群答疑 | 已支持，功能开关默认关闭 |
| `WECHAT_BRIDGE_URL` | 个人微信 Wechaty 桥接地址（如 `http://127.0.0.1:8787`） | 已支持；留空表示个人微信通知关闭 |
| `WECHAT_BRIDGE_TOKEN` | 后端调用桥接 `/send` 的 Bearer 口令（`SecretStr`） | 已支持；只在环境变量和桥接进程中使用，不写日志 |
| `WECHAT_NOTIFY_TARGETS` | 个人微信发送白名单与允许会话，逗号分隔的 `room:<群>` / `contact:<联系人>` | 已支持；至少一个目标，发送前客户端硬校验、入站只接受白名单会话，标识不回显到日志 |
| `WECHAT_NOTIFY_TEXT_LIMIT` / `WECHAT_BRIDGE_TIMEOUT_SECONDS` / `WECHAT_BRIDGE_MAX_ATTEMPTS` | 通知文本上限、桥接超时与重试次数（上限 3） | 已支持；默认 2000 / 10s / 3 |
| `WECHAT_ADMIN_USER_IDS` / `WECHAT_ALLOW_ALL_MEMBERS` | 个人微信指令授权 | 已支持；`WECHAT_ADMIN_USER_IDS` 为 sender ID 白名单，默认空时拒绝所有指令 |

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

3.0 按维护者授权接入个人微信号与个人微信群。个人微信由独立 `3.0/wechat-bridge/` Wechaty 进程负责扫码登录和发送，后端不保存二维码或登录态。

配置 `WECHAT_BRIDGE_URL` 和 `WECHAT_NOTIFY_TARGETS` 后启用；只填其中一项或只填 `WECHAT_BRIDGE_TOKEN` 会在启动时报 `ConfigError`。`WECHAT_BRIDGE_TOKEN` 应与桥接进程的 `WECHAT_BRIDGE_TOKEN` 一致。目标支持 `room:<个人微信群名或 ID>` 和 `contact:<个人联系人昵称、别名或 ID>`，也可以使用 `group:` 作为 `room:` 别名。

当前支持后端向个人微信群/联系人发送捞人、定制订单与告警通知，也支持个人微信入站文本消息经 `POST /api/wechat/events` 进入共享指令派发器（`pause` / `resume` / `status` / `reply` / `note` / `copysend` / `help`）。`WECHAT_NOTIFY_TARGETS` 同时是允许执行入站指令的会话白名单；`GET /api/wechat/status` 返回桥接登录态、目标数量、指令就绪状态与最近错误，`/healthz.wechat_configured` 表示是否启用。详细启动步骤、桥接协议和已知边界见[个人微信接入说明](wechat-personal.md)。

桌面端的「系统设置 → 个人微信配置」页可填写桥接地址、口令、发送白名单/允许会话、管理员与高级参数，保存并重启后端生效；还可通过受限 IPC 启动/停止由桌面托管的独立桥接进程、在系统浏览器打开扫码登录页，并通过后端 `POST /api/wechat/logout` 退出登录。`WECHAT_BRIDGE_URL`、通知长度、超时、重试和全员开关属于普通配置；口令、发送白名单/允许会话和 `WECHAT_ADMIN_USER_IDS` 含凭据或个人标识，只经 `safeStorage` 加密保存并注入后端环境变量，页面只显示“已配置”状态与后端返回的数量。桌面启动要求已保存的 `127.0.0.1:<端口>` HTTP 地址和桥接口令，登录态放在 userData，不进入仓库。

## 本地数据

学习数据默认位于 `service/data/learning/`，商品资料默认位于 `service/data/items/`；打包桌面版会把数据放到应用用户数据目录。运行数据不应加入版本控制。
