## 项目简介

一个 Electron 桌面端 Agent，自动监听闲鱼网页版客服消息，理解商品信息并自动回复，识别定制订单并转发 QQ 群，监控异常并每日总结，支持真人接管与恢复。

## 当前状态

| 模块 | 状态 |
|---|---|
| 后端：闲鱼管线、会话状态机、审计、回复护栏、多供应商 LLM | ✅ 可用（`XIANYU_BACKEND=mock` 即可跑通） |
| QQ 官方 Bot：WebSocket/webhook 接入、6 条指令、三类通知、被动回复 | ✅ 已实现（真实群接入只需配置 `group_openid` 与白名单；webhook 已支持 Ed25519 回调校验与验签） |
| 拟人化打字节奏、定制固定话术、`copysend` 文字+图片原样转发 | ✅ 已实现 |
| 群内 LLM 答疑（可选带买家上下文） | ✅ 已实现，默认关闭 |
| 桌面端（Electron UI） | ✅ 已实现（全部 7 个页面 + 密码门 / `safeStorage` 全量配置 + 扫码自动抓 Cookie + 商品资料看板 + 独立打包；91 passed） |
| 每日总结 / 话术学习 / 客户档案（`service/learning/`） | ✅ 已实现（数据只落本地 `service/data/learning/`；每天 `DAILY_SUMMARY_AT` 自动总结，话术过护栏后**直接生效**） |
| 异常识别 / 议价频率 / 高频问题聚合（`service/monitor/`） | ✅ 已实现（仅告警 / 只读；看板抓取 P3 已实现为可选依赖，只读抓取值） |
| 闲鱼图 → QQ 群真图（富媒体） | 🟡 QQ 侧已实现（原图直发、**不限文件大小**）；闲鱼推送里的图片 URL 已做尽力提取，真实报文字段待样本校验 |

## 它能做什么

- **商品信息应答**：买家询问商品信息时，基于商品详情自动回答，不编造属性
- **卖点表达**：从商品描述中提取卖点，突出价值，不使用绝对化用语
- **价格守线**：报价引用商品详情，议价时固定话术回应，不降价
- **定制订单转发**：识别定制图片，自动回复买家固定话术，并把买家图**以图片消息真发**到指定 QQ 群（最多 3 张，原图直发不限大小）
- **异常监控与告警**：识别恶意白嫖、骚扰、异常售后，向 QQ 群告警（仅告警，不自动处置）
- **每日总结**：每天 `DAILY_SUMMARY_AT`（默认 23:30）把当天「自动回复 + 真人回复 + 人工纠错」交给 LLM 总结，写本地 Markdown
- **话术沉淀**：从每日互动里提炼套路化回复，护栏过滤后入库，生成回复时按关键词注入提示词（越用越顺）
- **客户档案**：按买家记录业务要点（定制/诉求/真人口径，脱敏）；人工标记「已确认收货」后满 7 天前端提示可删，**删除由人工选择**
- **捞人机制**：遇到不确定的问题，回复固定话术并触发 QQ 群人工介入
- **真人接管与恢复**：真人介入后暂停自动回复，QQ 群指令恢复后加载上下文继续，保持口径一致
- **QQ 群接管闭环**：群里 `pause` / `resume` / `status` / `reply`（代发买家）/ `note`（只登记口径）/ `copysend`（把群里的文字+图片原样转发给买家）
- **QQ 事件接入**：WebSocket 网关主动收群消息，无需公网回调地址；同时保留 webhook 路由
- **拟人化节奏**：自动回复按字数模拟打字时间再发送，避免秒回像机器
- **群内答疑（可选）**：白名单成员 @机器人 提问 → LLM 回答，可带脱敏后的买家会话上下文

## 它不做什么

- 不承诺价格、交期、退款责任等履约条件
- 不索要买家手机号、地址、身份证等隐私信息
- 不引导买家脱离平台交易
- 不使用第三方逆向 QQ 协议，只走 QQ 官方 Bot API
- 不绕过闲鱼登录态，Cookie 只存系统钥匙串
- 不自动拉黑或拒绝服务，异常判定必须人工确认

## 技术栈

| 层 | 选型 |
|---|---|
| 桌面端 | Electron + React 18 + TypeScript |
| 后端 | Python 3.11 + FastAPI + Pydantic v2 |
| 闲鱼通道 | pyxianyu（WebSocket 私信协议 + 商品详情） |
| 会话状态 | Redis（auto / paused / closed + paused 期间消息缓冲） |
| LLM | OpenAI 兼容 API（DeepSeek / OpenAI） |
| QQ 通知 | QQ 官方 Bot API（主动消息 + 被动回复；事件接入用 WebSocket 网关，无需公网回调） |
| 看板抓取（P3，`@experimental`） | Playwright（鱼小铺数据看板页面，可选依赖 `dashboard`，独立进程只读） |
| 包管理 | pnpm（桌面端）、uv（后端） |

## 快速开始

### 0. 获取代码

```bash
git clone https://github.com/Whisper7081/OnlineShopAutoResponsor.git
cd OnlineShopAutoResponsor
```

### 1. 后端

```bash
cd service
uv sync
cp .env.example .env   # 填入 LLM API Key；QQ Bot 三项（AppID/AppSecret/目标群 openid）可留空先跑 mock
uv run uvicorn main:app --reload --port 8000
```

- 默认 `XIANYU_BACKEND=mock`，不连真实闲鱼也能跑通整条链路；真实通道需先跑 `scripts/xianyu_login.py`。
- QQ 是可选通道：三项全空 = 关闭；配齐后可用 `curl http://127.0.0.1:8000/api/qq/status` 查看状态（含 `ws_connected`）。
- 接入自检：`uv run python scripts/qq_check.py`（取 token）；加 `--watch 60` 在群里 @机器人 发 `/help`，会打印真实 `group_openid` 与发送者 openid。

### 2. 桌面端（开发态运行）

```bash
cd desktop
pnpm install
pnpm dev
```

桌面端启动后会自动拉起本地 Python 后端；全部后端环境变量均可在左侧「系统设置」中配置（密钥经 `safeStorage` 加密存储，点击「保存并重启后端」即可生效），无需手动编辑 `.env`。

### 3. 打包为独立 Windows 可执行程序（不依赖目标机装 Python / uv）

```powershell
# 1) 将 Python 后端与 pyxianyu 打包为独立 backend.exe
powershell -ExecutionPolicy Bypass -File service\scripts\build_backend.ps1

# 2) 生成免安装可直接双击运行的目录（desktop/release/win-unpacked/闲鱼客服助手.exe）
cd desktop
pnpm run package:dir

# 或生成 Windows 安装包（.exe）
pnpm run package:win
```

### 4. 首次登录闲鱼

桌面端启动后，进入左侧「登录态管理」按提示提交闲鱼网页版 Cookie（或点「打开闲鱼扫码登录（自动抓取）」）；后端会先在线校验有效性，通过后才写入系统钥匙串，服务重启后自动复用。页面展示保存时间与「按保存时间估算」的预计过期时间（非平台权威值），并提供「主动登出」删除本机钥匙串中的 Cookie。

## 配置项

| 环境变量 | 说明 |
|---|---|
| `LLM_API_KEY` | LLM 服务 API Key（单供应商模式） |
| `LLM_BASE_URL` | OpenAI 兼容接口地址（单供应商模式） |
| `LLM_MODEL` | 模型名称（默认 `deepseek-flash`） |
| `LLM_EXTRA_BODY` | 厂商私有请求字段（JSON）；默认对 DeepSeek 关闭思考模式 |
| `LLM_PROVIDERS_JSON` | 多供应商配置（JSON 数组，按 `priority` 依次尝试；也接受短名 `LLM_PROVIDERS`） |
| `LLM_PROVIDER` | 启动时激活的供应商名；留空 = `priority` 最小者，运行时可 `POST /api/llm/switch` 切换 |
| `SESSION_BACKEND` | `memory`（默认）或 `redis`（生产） |
| `XIANYU_BACKEND` | `mock`（默认，假通道）或 `pyxianyu`（真实通道，需先跑 `scripts/xianyu_login.py`） |
| `QQ_BOT_APPID` | QQ 开放平台机器人 AppID |
| `QQ_BOT_SECRET` | QQ 开放平台机器人 AppSecret（取 token 与回调签名共用，没有独立 Token） |
| `QQ_TARGET_GROUP_OPENID` | 接收定制通知、告警、每日总结的群 openid |
| `QQ_ADMIN_USER_IDS` | 允许发群指令的管理员**群成员 openid**（不是 QQ 号），逗号分隔；留空 = 拒绝所有指令 |
| `QQ_WS_ENABLED` | `true` = 后端主动连官方 WebSocket 网关收群事件（推荐，无需公网）；默认 `false` |
| `QQ_NL_ENABLED` | `true` = 白名单成员 @机器人 说人话，LLM 解析成提议、群里回 `yes` 才执行；默认 `false` |
| `QQ_CHAT_ENABLED` | `true` = 白名单成员 @机器人 提问 → LLM 回答到群里；默认 `false` |
| `QQ_CHAT_CONTEXT_ENABLED` | `true` = 群答疑附带买家会话上下文（只读、脱敏）；默认 `false` |
| `LEARNING_ENABLED` | `true` = 每日总结 + 话术学习 + 客户档案（数据只落 `service/data/learning/`）；默认 `true` |
| `DAILY_SUMMARY_AT` | 每日总结时间（本地 `HH:MM`），默认 `23:30` |
| `AUTO_REPLY_RATE_LIMIT_PER_MINUTE` | 自动回复频率上限（条/分钟，默认 `0` = 不限制）；超限只记录并审计 `reply.skipped`，不发送 |
| `HUMANLIKE_TYPING_ENABLED` | `true` = 自动回复前按字数模拟打字时间（默认 `true`） |
| `HUMANLIKE_MS_PER_CHAR` | 每字毫秒数，默认 `40`；配合 `HUMANLIKE_MIN/MAX_DELAY_MS`（默认 400 / 4000）钳制 |
| `XIANYU_COOKIE_TTL_HOURS` | 闲鱼登录态预计有效期（小时，默认 `24`）；仅按保存时间估算界面提示，非平台权威值 |
| `DASHBOARD_ENABLED` / `DASHBOARD_URL` | 鱼小铺看板只读抓取（P3，`@experimental`，默认关闭；需 `uv sync --extra dashboard`） |
| `REDIS_URL` | Redis 连接地址 |

Cookie 和登录态不放在 `.env`，由桌面端写入系统钥匙串（本地 CLI 调试时可跑 `scripts/xianyu_login.py`）。

QQ Bot 的完整配置项（发送重试、WS 订阅位、NL/群答疑限频等）与指令细节见 [docs/qq-bot.md](docs/qq-bot.md) §2–§3。

多供应商的动机、各厂商 `base_url`/模型名对照、切换与故障转移语义，见 [`docs/llm-providers.md`](docs/llm-providers.md)；
一条命令自检各家 API 是否连通：`cd service && uv run python scripts/llm_check.py`。

## 回复规则

客服 Agent 的回复策略写在 `agent/reply-rules.md`，服务启动时加载为 LLM 的 system prompt。修改该文件并重启服务即可调整 Agent 行为，无需改代码。该文件缺失时服务启动失败，不会静默使用默认规则。

## 会话状态机

每个买家会话在 Redis 中维护状态：

| 状态       | 含义    | Agent 行为  |
| -------- | ----- | --------- |
| `auto`   | 自动回复中 | 正常生成回复    |
| `paused` | 真人接管中 | 只记录消息，不回复 |
| `closed` | 会话结束  | 不再处理      |
|          |       |           |

状态切换触发方式：
- 进入 `paused`：Agent 判定不确定并捞人、桌面端手动暂停、QQ 群 `pause {buyer_id}` 指令
- 恢复 `auto`：QQ 群 `resume {buyer_id}` 指令（仅管理员白名单可用）
- 恢复时 Agent 加载最近 10 条消息（含 paused 期间买家消息和最近一条真人回复），保持口径一致

## QQ 群指令

| 指令 | 说明 |
|---|---|
| `pause {buyer_id}` | 暂停该买家会话的自动回复 |
| `resume {buyer_id}` | 恢复该买家会话的自动回复，并回显「口径基准」（最近一条真人回复） |
| `status {buyer_id}` | 查询该会话当前状态和最近消息摘要 |
| `reply {buyer_id} {内容}` | 真人接管：把内容经闲鱼发给该买家，并记为真人回复、暂停自动回复 |
| `note {buyer_id} {内容}` | 真人已在闲鱼侧回复过：只登记口径，供 Agent 恢复后对齐 |
| `copysend {buyer_id} {内容}` | 把这条消息的文字（及随消息附带的图片）**原样**转发给该买家，不经 LLM 改写；文字可空、只发图 |
| `help` | 用法说明 |

- 指令可省略 `/` 前缀，`／` 全角斜杠也兼容，指令名大小写不敏感，`@机器人` 前缀自动去掉；
- 发送者必须在 `QQ_ADMIN_USER_IDS`（群成员 openid）白名单，否则忽略并告警（审计 `qq.command.denied`）；
- 指令/问答回复走**被动回复**（带触发消息 `msg_id`），不消耗主动消息额度；捞人/定制/告警仍为主动推送；
- `pause` / `resume` / 状态切换都落审计；`reply` / `copysend` 成功后才写会话历史，发送失败不会污染会话。

## QQ 事件接入

- **推荐 WebSocket**：`QQ_WS_ENABLED=true` 后后端主动连 `wss://api.sgroup.qq.com/websocket`，
  Hello → Identify → 心跳 → Resume 自动重连，无需公网回调地址；
- **备用 webhook**：`POST /api/qq/events`，已实现 Ed25519 回调校验（op=13 返回 `{plain_token, signature}`）与事件推送验签（`X-Signature-Ed25519` / `X-Signature-Timestamp`，失败 401）；需要公网 HTTPS 回调地址，本地仍推荐 WebSocket；
- 连接状态可查：`curl http://127.0.0.1:8000/api/qq/status`（`ws_enabled` / `ws_connected` / `last_ws_event_at` / `last_ws_error`）。

## 拟人化与定制话术

- 自动回复发送前会按字数等待「打字时间」（`HUMANLIKE_*`），避免秒回像机器人；不想要可设 `HUMANLIKE_TYPING_ENABLED=false`。
- 买家发定制图/提「定制」时，先发 `agent/reply-rules.md` 里 `## 定制订单话术` 这段固定话术（卖家口吻，如「今晚有空时先把效果图发你，你觉得 OK 就可以下单」），再把需求转发到 QQ 群；改话术只改 `reply-rules.md`，不用改代码。

## 项目结构

```
xianyu-custom-agent/
├── AGENTS.md              # 编码智能体规范
├── README.md
├── 日志.md                # 交付与问题解决日志
├── agent/
│   └── reply-rules.md     # 客服运行时回复规则（含定制固定话术）
├── service/               # Python 后端（当前 566 passed / 1 skipped）
│   ├── xianyu/            # 闲鱼消息与商品信息适配层（mock / pyxianyu）
│   ├── agent/             # LLM 调用/切换、规则加载、回复护栏、意图解析、群答疑、买家上下文
│   ├── core/              # 跨层协议：审计、通知、群答疑、意图、上下文
│   ├── session/           # 会话状态机（memory / Redis）
│   ├── qq/                # QQ Bot：token、发送、指令、WS 网关、通知、事件接入
│   ├── learning/          # 每日总结、话术库、客户档案（本地文件，不进仓库）
│   ├── monitor/           # 经营侧监控：异常识别、议价频率、高频问题聚合、看板抓取（P3）
│   ├── scripts/           # 自检/登录/打包脚本（qq_check / xianyu_login / xianyu_probe / llm_check / build_backend.ps1）
│   ├── desktop_entry.py   # 独立打包版后端入口（PyInstaller）
│   └── main.py
├── desktop/               # Electron 33 + React 18 + TS strict + Vite + Tailwind + Zustand（91 passed）
├── scripts/               # 本地工具脚本（沙箱推送等）
└── docs/                  # qq-bot.md / learning.md / development-plan.md / xianyu-setup.md / llm-providers.md
```

## 仓库与协作

- **主仓库**：<https://github.com/Whisper7081/OnlineShopAutoResponsor>，默认分支 `main`。
- **审查后提交**：改动先落在本地工作区，经维护者审查通过后才 `git commit`；每次交付或解决完一个问题，都要向维护者确认是否需要 `git push`，未获同意不推送远端。
- **问题走 Issue**：缺陷、需求与风险先记录到 [GitHub Issues](https://github.com/Whisper7081/OnlineShopAutoResponsor/issues)（标题、现象、最小复现、影响范围、建议方案、关联 commit/PR），修复后链接并关闭；Issue 正文不留密钥与个人信息。
- **代码归属与覆盖**：仓库只接受 contributor 通过分支 / PR 修改；非 contributor 不得直接提交、也不得覆盖既有代码（含 force push、`git reset --hard` 后强推、整文件覆盖式重写）。`main` 建议开启分支保护并强制 review。
- **提交信息**：遵循 Conventional Commits（`feat:`、`fix:`、`refactor:`），一次提交只做一件事；正文末尾注明 `Model: <模型名>`。
- **变更日志**：每次交付与问题修复都在 [`日志.md`](日志.md) 追加一条记录（含使用的模型、做了什么、验证结果、遗留项、提交/推送状态）。

## 已知风险

- **闲鱼消息通道依赖社区逆向方案**：闲鱼官方未开放 IM 消息接口，收发消息依赖 pyxianyu，存在账号风控风险。建议先用小号验证，并保持人工接管开关可用。
- **流量/销量看板为二期功能**：闲鱼无公开卖家侧数据 API，二期计划用 Playwright 抓取鱼小铺看板页面，标记为 `@experimental`，核心链路不依赖。订单/售后告警优先走消息通道。当前已实现只读抓取（`uv sync --extra dashboard` + `DASHBOARD_ENABLED=true` + `DASHBOARD_URL`），数值均标注为抓取值，失败不影响主链路。
- **QQ 主动消息有条数限制**：指令与问答回复已走被动回复（不占额度），但**捞人/定制/告警通知**没有群侧触发消息，只能主动推送，高频场景需提前确认额度；额度不足时看审计 `qq.send.failed`。
- **copysend 的图片有时效风险**：QQ 图片链接带签名/过期时间，闲鱼侧拉取可能失败；失败时文字照发并在群里提示，审计 `qq.copysend` 记录成功/失败张数。
- **闲鱼图 → QQ 群真图**：QQ 侧上传+发送已实现且**不限图片大小**（原图直发，超大图由平台判定）；闲鱼推送里的图片 URL 已做尽力提取（`image.pics` / 图片容器 / base64 `custom.data`），但尚未用真实定制图推送验证，字段不对时补样本即可，QQ 侧不用改。
- **拟人化延迟会拉长响应**：默认每条自动回复等待 0.4–4 秒；排队消息多时更明显，可调小 `HUMANLIKE_MS_PER_CHAR` 或关闭。
- **自动回复涉及对外沟通**：上线前应在 `agent/reply-rules.md` 中把禁止承诺项写清楚，并在桌面端保留一键暂停。
- **话术学习是自动生效的**：每日总结提炼出的套路话术过 `check_reply` 护栏（价格/交期/绝对化/隐私/站外交易）后直接入库并注入提示词；如发现不合适的表达，编辑/删除 `service/data/learning/playbook.json` 即可，下一条生效。
- **客户档案是本地个人信息**：只存业务要点（写入前手机号/邮箱/长数字脱敏），数据目录不进仓库；删除由前端人工触发（`DELETE /api/learning/profiles/{buyer_id}`），不做自动清理。

## 开发

提交前必须通过：

```bash
# 后端
cd service && uv run ruff check . && uv run mypy . && uv run pytest

# 桌面端
cd desktop && pnpm lint && pnpm tsc --noEmit && pnpm test
```

编码规范见 `AGENTS.md`，客服回复规范见 `agent/reply-rules.md`。

交付流程：改动经维护者审查后，在 [`日志.md`](日志.md) 追加一条记录，并确认是否需要 `git push`；完整流程见 `AGENTS.md` §10。

沙箱内推送用 [`scripts/push_with_gcm.cmd`](scripts/push_with_gcm.cmd)（内部调用 `push_with_gcm.ps1`；从 Windows 凭据管理器读取 PAT，脚本不含 token；本机 git 的 credential helper 在沙箱中不可用）：

```powershell
scripts\push_with_gcm.cmd
```


