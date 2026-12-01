## 项目简介

一个 Electron 桌面端 Agent，自动监听闲鱼网页版客服消息，理解商品信息并自动回复，识别定制订单并转发 QQ 群，监控异常并每日总结，支持真人接管与恢复。

## 它能做什么

- **商品信息应答**：买家询问商品信息时，基于商品详情自动回答，不编造属性
- **卖点表达**：从商品描述中提取卖点，突出价值，不使用绝对化用语
- **价格守线**：报价引用商品详情，议价时固定话术回应，不降价
- **定制订单转发**：识别定制图片，自动回复买家并转发到指定 QQ 群
- **异常监控与告警**：识别恶意白嫖、骚扰、异常售后，向 QQ 群告警（仅告警，不自动处置）
- **每日总结**：汇总订单、待打印、待发货、工单、销售额、捞人记录、高频问题
- **捞人机制**：遇到不确定的问题，回复固定话术并触发 QQ 群人工介入
- **真人接管与恢复**：真人介入后暂停自动回复，QQ 群指令恢复后加载上下文继续，保持口径一致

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
| QQ 通知 | QQ 官方 Bot API |
| 看板抓取（二期） | Playwright（鱼小铺数据看板，`@experimental`） |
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
cp .env.example .env   # 填入 LLM API Key、QQ Bot AppID/AppSecret、目标 group_openid、管理员 QQ 白名单
uv run uvicorn main:app --reload --port 8000
```

### 2. 桌面端

```bash
cd desktop
pnpm install
pnpm dev
```

### 3. 首次登录闲鱼

桌面端启动后，按界面提示通过扫码或浏览器登录闲鱼网页版，获取登录 Cookie 并存入系统钥匙串。服务重启后自动复用。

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
| `QQ_BOT_SECRET` | QQ 开放平台机器人 AppSecret |
| `QQ_TARGET_GROUP_OPENID` | 接收定制通知、告警、每日总结的群 openid |
| `QQ_ADMIN_USER_IDS` | 允许发送 `resume` / `pause` / `status` 指令的管理员 QQ 白名单，逗号分隔 |
| `REDIS_URL` | Redis 连接地址 |

Cookie 和登录态不放在 `.env`，由桌面端写入系统钥匙串。

QQ Bot 的完整配置项（WebSocket 接入、自然语言指令、群答疑等）见 [docs/qq-bot.md](docs/qq-bot.md) §2。

多供应商的动机、各厂商 `base_url`/模型名对照、切换与故障转移语义，见 [`docs/llm-providers.md`](docs/llm-providers.md)；
一条命令自检各家 API 是否连通：`cd service && uv run python scripts/llm_check.py`。

## 回复规则

客服 Agent 的回复策略写在 `agent/reply-rules.md`，服务启动时加载为 LLM 的 system prompt。修改该文件并重启服务即可调整 Agent 行为，无需改代码。该文件缺失时服务启动失败，不会静默使用默认规则。

## 会话状态机

每个买家会话在 Redis 中维护状态：

| 状态 | 含义 | Agent 行为 |
|---|---|---|
| `auto` | 自动回复中 | 正常生成回复 |
| `paused` | 真人接管中 | 只记录消息，不回复 |
| `closed` | 会话结束 | 不再处理 |

状态切换触发方式：
- 进入 `paused`：Agent 判定不确定并捞人、桌面端手动暂停、QQ 群 `pause {buyer_id}` 指令
- 恢复 `auto`：QQ 群 `resume {buyer_id}` 指令（仅管理员白名单可用）
- 恢复时 Agent 加载最近 10 条消息（含 paused 期间买家消息和最近一条真人回复），保持口径一致

## QQ 群指令

| 指令 | 说明 |
|---|---|
| `resume {buyer_id}` | 恢复该买家会话的自动回复 |
| `pause {buyer_id}` | 暂停该买家会话的自动回复 |
| `status {buyer_id}` | 查询该会话当前状态和最近消息摘要 |

指令发送者必须在 `QQ_ADMIN_USER_IDS` 白名单中，否则忽略并告警。

## 项目结构

```
xianyu-custom-agent/
├── AGENTS.md              # 编码智能体规范
├── README.md
├── 日志.md                # 交付与问题解决日志
├── agent/
│   └── reply-rules.md     # 客服运行时回复规则
├── service/               # Python 后端
│   ├── xianyu/            # 闲鱼消息与商品信息适配层
│   ├── agent/             # LLM 调用、规则加载、意图分类
│   ├── session/           # 会话状态机
│   ├── qq/                # QQ Bot 封装与群指令解析
│   ├── monitor/           # 异常识别、每日总结、看板抓取（experimental）
│   └── main.py
├── desktop/               # Electron + React（尚未初始化，规范见 AGENTS.md §11）
├── scripts/               # 本地工具脚本（沙箱推送等）
└── docs/
```

## 仓库与协作

- **主仓库**：<https://github.com/Whisper7081/OnlineShopAutoResponsor>，默认分支 `main`。
- **审查后提交**：改动先落在本地工作区，经维护者审查通过后才 `git commit`；每次交付或解决完一个问题，都要向维护者确认是否需要 `git push`，未获同意不推送远端。
- **问题走 Issue**：缺陷、需求与风险先记录到 [GitHub Issues](https://github.com/Whisper7081/OnlineShopAutoResponsor/issues)（标题、现象、最小复现、影响范围、建议方案、关联 commit/PR），修复后链接并关闭；Issue 正文不留密钥与个人信息。
- **代码归属与覆盖**：仓库只接受 contributor 通过分支 / PR 修改；非 contributor 不得直接提交、也不得覆盖既有代码（含 force push、`git reset --hard` 后强推、整文件覆盖式重写）。`main` 建议开启分支保护并强制 review。
- **提交信息**：遵循 Conventional Commits（`feat:`、`fix:`、`refactor:`），一次提交只做一件事。
- **变更日志**：每次交付与问题修复都在 [`日志.md`](日志.md) 追加一条记录（做了什么、验证结果、遗留项、提交/推送状态）。

## 已知风险

- **闲鱼消息通道依赖社区逆向方案**：闲鱼官方未开放 IM 消息接口，收发消息依赖 pyxianyu，存在账号风控风险。建议先用小号验证，并保持人工接管开关可用。
- **流量/销量看板为二期功能**：闲鱼无公开卖家侧数据 API，二期计划用 Playwright 抓取鱼小铺看板页面，标记为 `@experimental`，核心链路不依赖。订单/售后告警优先走消息通道。
- **QQ 官方 Bot 主动消息有条数限制**：高频推送场景需提前确认额度。
- **自动回复涉及对外沟通**：上线前应在 `agent/reply-rules.md` 中把禁止承诺项写清楚，并在桌面端保留一键暂停。

## 开发

提交前必须通过：

```bash
# 后端
cd service && uv run ruff check . && uv run mypy . && uv run pytest

# 桌面端（desktop/ 初始化后生效）
cd desktop && pnpm lint && pnpm tsc --noEmit && pnpm test
```

编码规范见 `AGENTS.md`，客服回复规范见 `agent/reply-rules.md`。

交付流程：改动经维护者审查后，在 [`日志.md`](日志.md) 追加一条记录，并确认是否需要 `git push`；完整流程见 `AGENTS.md` §10。

沙箱内推送用 [`scripts/push_with_gcm.cmd`](scripts/push_with_gcm.cmd)（内部调用 `push_with_gcm.ps1`；从 Windows 凭据管理器读取 PAT，脚本不含 token；本机 git 的 credential helper 在沙箱中不可用）：

```powershell
scripts\push_with_gcm.cmd
```
