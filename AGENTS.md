# AGENTS.md — xianyu-custom-agent 工作约定

> 本文件由四部分约定合并而成：**通用工作约定**（§4）、**项目与后端约定**（§1–§3、§5–§9）、**仓库与交付流程**（§10）、**桌面端开发规范与契约对照**（§11–§13）。
> 冲突时以限制更严、指向更具体者为准：项目硬性规则（§5–§7）优先于通用建议；§11–§13 是桌面端的权威约定，与 §5.2 / §6 / §7 互相引用。
> §12（配置字段）与 §13（接口）按**当前后端实际实现**校准：未实现的能力一律标注「待实现」，不得当作已可用。

## 1. 项目概述
- **项目名称**：xianyu-custom-agent
- **一句话描述**：Electron 桌面端 Agent，自动监听闲鱼网页版客服消息，理解商品信息并自动回复，识别定制订单并转发 QQ 群，监控异常并每日总结，支持真人接管与恢复。
- **核心链路**：闲鱼消息 → 会话状态机 → Agent 决策 → 自动回复 / 捞人 / 告警 → QQ 群通知
- **仓库结构**：
  - `desktop/` — Electron 桌面端（结构见 §11.1；已实现 7 个页面、密码门 / `safeStorage` 全量配置、扫码自动抓 Cookie、商品资料看板与独立打包）
  - `service/` — Python 后端服务（已可运行，接口见 §13.1）
    - `service/xianyu/` — 闲鱼适配层：`mock`（默认）与 `pyxianyu` 真实通道（待真实账号校准字段）
    - `service/agent/` — LLM 客户端、多供应商注册与切换、reply-rules 加载、回复护栏；另含 `chat.py`（群内答疑）、`context.py`（买家上下文只读）、`intent.py`（LLM 意图解析）实现
    - `service/session/` — 会话状态机 + 存储（memory / Redis 双实现）
    - `service/core/` — 跨层协议与基础件：`audit.py`（审计）、`notify.py`（通知协议）、`chat.py`（群答疑协议）、`context.py`（上下文协议）、`intent.py`（意图协议）
    - `service/qq/` — QQ 官方 Bot **已实现**：`token.py`、`client.py`、`commands.py`、`events.py`、`dispatcher.py`、`notify.py`、`gateway.py`、`ws_worker.py`、`ingest.py`、`runtime.py`、`models.py`（说明见 `docs/qq-bot.md`）
    - `service/learning/` — 每日总结、话术库、客户档案（本地文件；说明见 `docs/learning.md`）
    - `service/monitor/` — 经营侧监控：异常识别（退款不退货/虚假物流/辱骂骚扰/脱离平台，仅告警不处置）、议价频率告警、高频问题聚合（本地流水只读统计）、看板抓取（`dashboard.py`，P3 `@experimental`，独立进程、只读）
    - `service/items_kb.py` — 本地商品资料库（商品快照、补充文字 `notes.md`、防串货别名、本地图片与发送说明）
    - `service/tests/` — pytest（当前 566 passed / 1 skipped，含 QQ、learning、monitor、限流与补口接口用例；QQ 覆盖表见 `docs/qq-bot.md` §8）
    - `service/scripts/` — 登录 / 自检 / 打包脚本（`xianyu_login.py`、`xianyu_probe.py`、`llm_check.py`、`qq_check.py`、`build_backend.ps1`）
    - `service/desktop_entry.py` — 独立打包版后端入口（PyInstaller）
  - `agent/reply-rules.md` — 客服运行时回复规则，由 Python 加载为 system prompt
  - `docs/` — 架构、接入与环境说明（`development-plan.md`、`xianyu-setup.md`、`llm-providers.md`、`qq-bot.md`、`learning.md`）
  - `scripts/` — 仓库工具脚本（沙箱推送 `push_with_gcm.ps1` / `.cmd`）
  - `日志.md` — 交付与问题解决日志（每次交付/修复追加一条，见 §10）

## 2. 技术栈（精确版本）
- **桌面端**：Electron 28+、React 18、TypeScript 5.x（strict）、Vite 5、React Router 6
- **桌面端状态与样式**：Zustand（只存 UI 状态与会话列表缓存，不存凭证）、Tailwind CSS 3（禁止内联 style）
- **桌面端进程**：主进程（窗口 / 系统安全存储 / Python 子进程 / IPC）+ preload（`contextBridge` 白名单）+ 渲染进程（纯 UI）
- **桌面端测试**：Vitest + React Testing Library
- **后端**：Python 3.11+，FastAPI，Pydantic v2，httpx，websockets（QQ WebSocket 网关）
- **闲鱼通道**：`pyxianyu`（WebSocket 私信协议 + 商品详情，需 Cookie 登录态）
- **会话状态**：Redis（生产）/ 内存（默认开发）；paused 期间消息缓冲
- **LLM**：OpenAI 兼容 API（DeepSeek / OpenAI 均可；支持多供应商按 priority 故障转移）
- **QQ 通知**：QQ 官方 Bot API（主动消息 `/v2/groups/{group_openid}/messages` + 被动回复）；事件接入支持 **WebSocket 网关**（默认推荐，无需公网）与 webhook `POST /api/qq/events`（已实现 Ed25519 回调校验 op=13 与请求验签）
- **看板抓取（P3）**：Playwright（鱼小铺数据看板页面，`@experimental`；可选依赖 `dashboard` extra，独立进程只读抓取，失败不影响主链路）
- **包管理**：桌面端 `pnpm`，后端 `uv`
- **测试**：后端 `pytest`，桌面端 `vitest`

## 3. 常用命令
| 用途 | 命令 |
|------|------|
| 安装后端依赖 | `cd service && uv sync` |
| 启动后端 | `cd service && uv run uvicorn main:app --reload --port 8000` |
| 后端测试 | `cd service && uv run pytest` |
| 后端 lint | `cd service && uv run ruff check .` |
| 后端类型检查 | `cd service && uv run mypy .` |
| 健康检查 / 接口文档 | `curl http://127.0.0.1:8000/healthz`、`http://127.0.0.1:8000/docs` |
| QQ 接入自检（取 token / 收群事件 / 发测试消息） | `cd service && uv run python scripts/qq_check.py` |
| 安装桌面依赖 | `cd desktop && pnpm install` |
| 启动桌面端 | `cd desktop && pnpm dev` |
| 桌面端测试 | `cd desktop && pnpm test` |
| 桌面端类型检查 | `cd desktop && pnpm tsc --noEmit` |
| 桌面端 lint | `cd desktop && pnpm lint` |
| 桌面端构建 | `cd desktop && pnpm build` |
| 桌面端免安装打包（含 `backend.exe`） | `cd desktop && pnpm run package:dir` |
| 桌面端 NSIS 安装包 | `cd desktop && pnpm run package:win` |
| 构建独立后端 `backend.exe` | `powershell -ExecutionPolicy Bypass -File service\scripts\build_backend.ps1` |
| 查看改动 | `git status --short && git diff` |
| 本地提交（审查通过后） | `git add -A && git commit -m "<type>: <摘要>"` |
| 推送到远端（须先询问维护者） | `git push origin main` |
| 沙箱内推送（凭据来自凭据管理器，脚本不含 token） | `scripts\push_with_gcm.cmd` |

**提交前必须通过**：`uv run ruff check . && uv run mypy . && uv run pytest`（后端）；`pnpm lint && pnpm tsc --noEmit && pnpm test`（桌面端）。

本节同时是 §4.5 交付验收的依据。

**交付流程**：改动 → 维护者审查 → 写 `日志.md` → 询问是否提交/推送，详见 §10。

## 4. 工作流程（通用约定）

### 4.1 理解任务
- 先明确用户要的结果、任务范围和验收条件。改动前阅读相关项目说明、交接记录和职责约定，检查工作区状态，保留已有改动。
- 对已明确且可逆的工作直接推进；遇到影响目标、权限或不可逆结果的关键不确定性时，再向用户确认（权限判断见 §7）。
- 按任务选择适用的技能和流程，从当前环境读取技能说明。只报告实际使用的工具、技能和保护机制。
- 需求不明确先提问，不自行假设业务承诺（价格、交期、退款责任），详见 §9。

### 4.2 实现与协作
- 优先复用项目现有实现、约定和平台能力。新增依赖、抽象或兜底须解决明确问题。同步完成必要的关联修改，到达验收标准后收尾。
- 多人或多智能体协作时明确职责。共享文件和配置同一时间由一方负责写入，接管时记录已完成事项、待办和复现方法。
- 共享接口、类型和数据契约采用同一权威定义。变更时同步调用方、测试和文档，必要时说明兼容性和迁移方式。
- 依赖增减、`agent/reply-rules.md`、适配层/状态机/QQ 封装、CI 与包配置的改动，按 §7「确认后执行」先取得确认。
- **接口契约以 §13 为准**：新增或变更接口先改后端（含 pytest），再改前端（含 vitest），并在 §13 登记；前端不得调用 §13 未列出的接口，也不得对「待补接口」伪造数据。

### 4.3 来源与数据
- 让关键来源和核对依据可追溯。按实际证据记录来源定位、原文留存、机器校验和人工审核的进度。缺失、未核实或不支持的内容保留原有状态。
- 将测试数据与真实数据隔离。审核状态依据实际记录填写。
- 凭据、个人信息和敏感日志留在版本库之外，交付前检查是否误带（Cookie / AppSecret / AppID / API Key 的存放要求见 §5.1、§5.3、§12）。
- 闲鱼、QQ、看板数据的取用边界见 §5.6：核心链路只依赖消息通道与本地数据库，不虚构官方接口能力。

### 4.4 审查与反馈
- 先检查实际产物是否解决用户的问题，再检查细节。结论限定在已审范围，整体结论要有整体证据。
- 收到反馈时先弄清问题及相关内容原本承担的作用，再决定如何调整。借鉴已有做法时先理解它为何有效。发现判断有误就明确更正。
- 遇到 lint / 类型 / 测试失败，修复后再继续，禁止注释掉失败检查（见 §9）。

### 4.5 验证与交付
- 运行与改动直接相关的检查，根据实际使用入口验证结果。分别记录本地检查、集成验证和最终验收的完成情况。
- 交付时说清已完成的内容、实际验证结果、仍待处理的问题和复现方法。按需记录团队下一次能复用的操作步骤。
- 提交前跑通 §3 的检查；未运行测试不得声称任务完成（§7.3）。
- 桌面端 UI 改动需附手动验证路径（本地起后端 + `pnpm dev`，或说明依赖的待补接口），仅靠类型检查不算验证通过。
- 每次交付或解决完一个问题：先向 `日志.md` 追加一条记录（做了什么、**使用的模型**、验证结果、遗留项），再询问维护者是否需要 `git push`；未获确认不得推送远端，本地 commit 也应在审查通过后进行（见 §10）。

### 4.6 沟通
- 回复用自然、具体、简洁的语言，保留执行所需的细节和限制。发送前核对答复是否回应了用户的目标，判断是否有证据支持。

## 5. 代码硬性规则

### 5.1 Python
- 禁止裸 `except:`，必须捕获具体异常。
- 所有对外函数必须有类型标注，Pydantic 模型用于所有跨层数据结构。
- 禁止在业务代码中硬编码 Cookie、AppSecret、AppID、API Key，全部走环境变量或系统钥匙串。

### 5.2 TypeScript / React
- 禁止 `any`，不确定用 `unknown` 并收窄；跨进程 / 跨网络的数据结构必须来自 `desktop/src/shared/` 的共享类型，禁止在组件里重新声明一份。
- 只使用函数组件 + Hooks，禁止 class 组件。
- 组件文件 PascalCase，工具函数 camelCase，Hook 以 `use` 开头。
- 样式一律 Tailwind class，禁止内联 `style`、禁止新增独立 CSS 文件（全局 `index.css` 只允许放 Tailwind 指令与 CSS 变量）。
- 所有请求必须经 `desktop/src/renderer/api/client.ts`，禁止组件内直接 `fetch`/`axios`。
- 服务端数据不复制进 Zustand：会话列表只做缓存与去重，界面状态一律以后端返回为准。

### 5.3 闲鱼通道
- 所有闲鱼消息收发必须经过 `service/xianyu/` 适配层，**禁止在 Agent 逻辑中直接调用 pyxianyu**。
- 商品信息只通过 `get_item_info(item_id)` 获取，禁止 Agent 编造商品属性。
- Cookie 和登录态只允许存储在系统钥匙串，禁止写入 `.env`、日志或数据库明文。
- 消息处理必须幂等：同一 `msg_id` 重复到达不得重复回复或重复发 QQ 群。

### 5.4 会话状态管理
- 每个买家会话维护状态：`auto` / `paused` / `closed`，存储在 Redis。
- `paused` 状态下禁止任何自动回复，消息只写入会话历史。
- 恢复 `auto` 时，Agent 必须加载 paused 期间的全部历史消息后再生成回复。
- 会话状态切换必须落审计日志：触发原因（Agent不确定/手动/QQ指令）、操作人、时间戳。

### 5.5 Agent 回复
- **客服 Agent 的 system prompt 必须从 `agent/reply-rules.md` 加载**，禁止把回复规则硬编码在 Python 文件里。
- `agent/reply-rules.md` 缺失时服务必须启动失败并报错，不允许静默使用默认规则。
- LLM 返回内容在发送前必须经过规则校验（长度、敏感词、是否包含价格/交期承诺），校验不通过则降级为人工接管。

### 5.6 数据源约束
- 订单/售后状态优先走 pyxianyu 消息通道。
- 流量/销量看板数据为**二期功能**，标记 `@experimental`，不得在核心链路中依赖。
- 每日总结中“销售额/待发货/待处理工单”从订单消息和本地数据库聚合，不得声称从闲鱼官方 API 获取。
- 每日总结由 `service/learning/` 从本地互动流水（买家消息/自动回复/真人回复/捞人/定制）聚合；流水里没有的销售额、订单数、物流等数据一律**不得编造**。

### 5.7 QQ 群指令
- 支持指令：`pause {买家昵称或buyer_id}`、`resume {买家昵称或buyer_id}`、`status {买家昵称或buyer_id}`、`reply {买家昵称或buyer_id} {内容}`（代发买家并记真人回复）、`note {买家昵称或buyer_id} {内容}`（只登记真人口径）、`copysend {买家昵称或buyer_id} {内容}`（把指令文字与随消息附带的图片原样转发给买家，不经 LLM 改写，自动暂停）、`help`；允许 `/`、`／` 前缀与 `@机器人` 标记，大小写不敏感。买家参数支持闲鱼昵称精确匹配（含空格时用双引号包裹，重名时拒绝执行并列出候选 `buyer_id`，查无此昵称不新建会话）。
- 指令发送者默认须在 `QQ_ADMIN_USER_IDS`（**群成员 openid**）白名单中，否则忽略并告警（审计 `qq.command.denied`）；若配置 `QQ_ALLOW_ALL_GROUP_MEMBERS=true`（或白名单填 `*`），则群内任意成员 `@机器人` 均可使用（仅建议用于内部群，仍受限流保护）。
- `resume` 后 Agent 回复必须引用最近一条真人回复的内容作为口径基准（提示词注入「[口径基准]」）。
- 群消息发送失败必须记录审计日志，不自动重试超过 3 次。

### 5.8 依赖管理
- 未经确认，不得新增或删除依赖。
- 禁止引入与 `pyxianyu` 功能重叠的闲鱼第三方库。
- 禁止使用第三方逆向 QQ 协议。

## 6. 架构约束
- **单向依赖**：`desktop/` 只通过 FastAPI 接口与 `service/` 通信，禁止桌面端直接调用闲鱼或 QQ API（QQ「测试连接」是唯一例外：主进程直连 QQ 开放平台鉴权接口，Secret 不出主进程，见 §11.6）。
- **适配层隔离**：`service/xianyu/` 和 `service/qq/` 不得导入 `service/agent/`。
- **跨层能力走 core 协议**：通知、群答疑、意图解析、买家上下文等跨层能力在 `service/core/` 定义协议，由 `service/agent/` 提供实现并经依赖注入使用；适配层（`xianyu/`、`qq/`）只依赖 `core/`、`session/`、`config`，不得直接依赖 `agent/`。
- **QQ 事件接入**：优先用 WebSocket 网关（`QQ_WS_ENABLED=true`，无需公网）；webhook（`POST /api/qq/events`）已实现 Ed25519 签名校验（`cryptography` 依赖）：op=13 返回 `{plain_token, signature}`，事件推送校验 `X-Signature-Ed25519` / `X-Signature-Timestamp`，验签失败返回 401 并审计 `qq.webhook.signature_denied`。
- **学习/记忆数据本地化**：每日总结、话术库、客户档案只落 `service/data/learning/`（`.gitignore` 忽略，不进仓库）；客户档案删除只由人工在前端选择触发，不自动清理。每日总结定时任务按**单进程**假设实现（多实例部署需外部调度或分布式锁）。
- **会话状态机**：Agent 每次生成回复前必须检查会话状态，`paused` 直接跳过。
- **审计日志**：所有写操作（自动回复、QQ 群发送、状态切换、告警）必须落审计日志，包含时间、msg_id、内容摘要、结果。
- **人工接管**：桌面端必须提供“暂停自动回复”开关，开启后 Agent 只记录不回复。
- **Electron 进程边界**：主进程负责窗口、`safeStorage` 密钥存储、Python 子进程生命周期与 IPC 路由；渲染进程只做 UI，禁止访问文件系统、钥匙串、环境变量与 Node API（§11.2）。
- **preload 白名单**：`contextBridge` 只暴露显式方法，禁止暴露通用 `ipcRenderer.send/invoke`；每个方法有明确入参与返回类型（§11.3）。
- **配置注入**：主进程把 `config.json` 与 `safeStorage` 解密后的值作为环境变量传给 Python 子进程；后端只读环境变量，**不得读 `config.json`**；桌面端不得写 `.env`（§12）。
- **契约单一来源**：运行期契约以 FastAPI `/docs` 为准，前端类型同步到 `desktop/src/shared/`；§13 为登记表，未登记接口不得使用。

## 7. 权限分层

### 7.1 自动执行
- 读取文件、搜索代码、运行 lint / 类型检查 / 测试
- 在 `service/` 和 `desktop/src/renderer/`、`desktop/src/shared/` 内创建或修改普通业务代码
- 运行本地开发服务器、`pnpm dev`、`pnpm build`
- 更新 `日志.md`（追加记录）

### 7.2 确认后执行
- 安装或删除依赖（含桌面端新增 npm 包、后端新增 Python 包）
- 修改 `agent/reply-rules.md`
- 修改 `service/xianyu/` 适配层、`service/session/` 状态机或 QQ Bot 封装
- 修改 `service/main.py` 的路由 / 接口契约或 `.env.example`
- 修改 `desktop/src/main/`（窗口、密钥存储、子进程管理）、`desktop/src/preload/`、新增或变更 IPC 通道
- 修改 `desktop/package.json`、`vite.config.ts`、Electron 打包 / 构建配置
- 修改 CI 配置、`pyproject.toml`、`package.json`
- 删除任何已有文件
- `git commit`、`git push`，创建/关闭 Issue，开/合并 PR
- 修改 `AGENTS.md`、`README.md`、`日志.md` 或 `.github/` 下的治理与 CI 配置

### 7.3 绝对禁止
- 硬编码 Cookie、AppSecret、AppID、API Key
- 修改 `.env` 文件内容
- 使用第三方逆向 QQ 协议
- 在未运行测试的情况下声称任务完成
- `git push --force`
- 覆盖他人提交、`git reset --hard` 丢弃他人改动、未经审查的 `git push`
- 将 GitHub 凭据、Cookie 或 `.env` 内容写入仓库、提交信息或日志
- 渲染进程使用 `require` / `import` Node 内置模块，或访问文件系统、钥匙串、环境变量
- 关闭 `contextIsolation`、开启 `nodeIntegration`，或把 Node 能力直接暴露给渲染进程
- 把 Cookie、token、AppSecret、LLM Key 写入 `localStorage` / `sessionStorage` / Zustand / 日志 / `config.json` 明文
- 绕过 §11.6 的密码门与 session token 校验执行配置读写 IPC
- 前端自行推断会话状态（`paused` / `closed`）或伪造后端未实现的数据（§13.2）
- 前端直接把后端原始错误码 / 堆栈展示给用户

## 8. 编码风格
- Python：ruff 默认规则，行宽 100，双引号。
- TypeScript：2 空格缩进，单引号，Prettier 管理格式；ESLint 必过。
- React：组件文件 PascalCase、文件内默认导出组件；Hook 单文件单职责。
- Tailwind：class 顺序按 布局 → 尺寸 → 间距 → 颜色 → 状态；条件 class 用工具函数拼接，禁止字符串手拼易错逻辑。
- 提交信息遵循 Conventional Commits：`feat:`、`fix:`、`refactor:`。
- 提交信息必须注明完成本次改动所用的模型：在正文末尾加 `Model: <模型名>` 行（如 `Model: Claude Opus 5.5 (Medium)`；多模型协作时逐个列出，人工完成写 `Model: human`），见 §10。

## 9. 异常处理
- 需求不明确先提问，不自行假设业务承诺（价格、交期、退款责任）。
- 改动范围最小化，禁止顺手重构无关代码。
- 遇到 lint / 类型 / 测试失败，修复后再继续，禁止注释掉失败检查。
- 桌面端错误必须映射为用户可读文案（§11.7），统一走全局 Toast，禁止 `alert`；后端错误结构以 FastAPI `{detail}` 为准，前端只做映射，不做基于字符串匹配的业务判断。
- 后端不可用（未启动 / 端口占用 / 崩溃）时，界面必须明确提示「无法连接本地服务」，并保留「重启后端」入口，不得白屏或静默重试。

## 10. 仓库与交付流程

- **远端仓库**：<https://github.com/Whisper7081/OnlineShopAutoResponsor>，默认分支 `main`。
- **提交节奏**：本地改动 → 维护者审查 → 按意见修订 → `git commit` → 询问是否 `git push`。每次交付、修复完问题都要单独询问一次，未获同意不得推送远端。
- **推送方式**：本机沙箱内 git 的 credential helper 不可用（必经 msys `sh.exe`，被沙箱管道限制阻断），统一用 `scripts\push_with_gcm.cmd`（内部调用 `scripts/push_with_gcm.ps1`）推送：脚本从 Windows 凭据管理器读取 PAT，经 `http.extraHeader` 认证，自身不含任何密钥；网络不稳定时脚本会重试。
- **分支与 PR**：`main` 应开启分支保护（必须 review、禁止 force push）；功能与修复走 `feat/*`、`fix/*` 分支并提交 PR，合并前经维护者审查。不得改写他人提交。
- **同步先于改动**：动代码前先把本地同步到远端最新（`git pull --rebase` 或 merge），保留他人已有改动；冲突按原意合并，不静默丢弃。
- **提交信息**：遵循 Conventional Commits（§8），一次提交只做一件事；关联 Issue 用 `Fixes #N`；正文末尾必须有 `Model: <模型名>` 行，写清本次改动实际使用的模型（人类可读名称，含档位，如 `Claude Opus 5.5 (Medium)`）。
- **Issue 流程**：发现缺陷、需求或风险 → 先在 GitHub Issues 建单（标题、现象、最小复现、影响范围、建议方案、关联 commit/PR），修复后链接并关闭；Issue 正文不留密钥与个人信息。
- **日志**：每次交付、修复问题向 `日志.md` 追加一条（日期、类型、**模型**、范围、改动、验证、遗留、commit/push 状态、关联 Issue），只追加不覆盖历史。「模型」字段写清本次实际使用的模型（人类可读名称，含档位；中途切换或多智能体协作时逐个列出并注明分工），不得省略或写「AI」等笼统说法。
- **不入库**：`node_modules/`、桌面端构建产物（`dist/`、`out/`、`release/`）、后端缓存与运行数据（见 `.gitignore`）。
- **权限边界**：仓库只接受 contributor 的改动；非 contributor 不得直接提交或覆盖既有代码（含强推、`git reset --hard` 后强推、整文件覆盖式重写）。agent 作为 contributor 仍须经维护者审查。
- **凭据**：GitHub 凭据只走系统凭据管理器，不得写入仓库、提交信息、日志或对话内容。

## 11. 桌面端开发规范

### 11.1 工程与技术栈
- Electron 28+、React 18、TypeScript 5.x（strict）、Vite 5、React Router 6、Zustand、Tailwind CSS 3、Vitest + React Testing Library。
- 目录结构（由主进程 / preload / 渲染进程三层隔离）：

```
desktop/
├── src/
│   ├── main/            # Electron 主进程：窗口、safeStorage、Python 子进程、IPC 路由
│   ├── preload/         # contextBridge 暴露的受限 API（白名单 + 类型）
│   ├── renderer/
│   │   ├── pages/       # 页面级组件
│   │   ├── components/  # 通用组件
│   │   ├── stores/      # Zustand store（仅 UI 状态与会话列表缓存）
│   │   ├── api/         # 后端 HTTP 封装（client.ts）
│   │   └── hooks/       # 自定义 Hook
│   └── shared/          # 主进程 / preload / 渲染进程共享的类型与常量
├── vite.config.ts
├── package.json
└── tsconfig.json
```

### 11.2 进程架构（硬性）
- **主进程**负责：窗口管理、系统安全存储（`safeStorage`）、启动/停止并探活 Python 后端子进程、IPC 路由、管理密码与 session token。
- **渲染进程**只做 UI，**禁止**直接访问文件系统、钥匙串、环境变量、Node API。
- `nodeIntegration: false`、`contextIsolation: true`、保持 Electron 默认 sandbox 开启；所有敏感能力经 preload 的 `contextBridge` 暴露。
- Python 子进程：开发态由主进程启动 `uv run uvicorn main:app --port 8000`；启动前做 `/healthz` 探活（重试若干次），失败时在 UI 展示可读错误与日志入口。
- 子进程退出/崩溃：主进程记录原因、通知渲染进程、提供「重启后端」操作；不得静默吞掉。

### 11.3 preload 与 IPC 规范
- 每个暴露的方法必须独立、有入参与返回类型（`desktop/src/shared/` 定义），禁止暴露通用 `ipcRenderer.send` / `invoke`。
- 通道命名 `domain:action`（如 `config:read`、`config:save`、`session:pause`、`backend:restart`）。
- 配置读写类 IPC（`config:*`）**必须校验 session token**，未授权直接抛错（§11.6）。
- 主进程对 IPC 入参做校验（类型、长度、枚举），非法入参返回可读错误，不执行副作用。
- 渲染进程调用 IPC 失败时拿到的是可读错误码，由 `client.ts` / Toast 统一映射。

### 11.4 渲染进程规则
- 禁止在渲染进程保存 Cookie、token、AppSecret 等任何凭证；凭证状态只显示「已配置 / 未配置」。
- 业务判断（会话状态、是否可恢复、告警级别）一律由后端返回，前端不做二次判断；会话状态展示必须与后端一致。
- 轮询或 WebSocket 更新会话列表时必须去重与节流，避免频繁重渲染。
- 错误提示统一走全局 Toast，禁止 `alert`；写操作按钮（暂停、恢复、重新加载规则、保存配置）必须有 loading 与二次确认。
- 所有请求经 `desktop/src/renderer/api/client.ts`：统一 baseURL、超时、错误映射；禁止硬编码后端地址（来自配置）。

### 11.5 页面清单与依赖接口
开发顺序即下表顺序；「状态」列按 §13 现状标注，未就绪的接口不得由前端假造。

| 顺序 | 页面 | 依赖接口 | 当前状态 |
|---|---|---|---|
| 1 | 登录态管理（扫码/浏览器登录入口、登录状态与过期时间、登出） | `GET /api/xianyu/status`（**已有**，返回 `cookie_configured`/`unb_masked`/`auth_detail`/`saved_at`/`expires_at`）；`POST /api/xianyu/login`（**已有**：粘贴 Cookie 或内置扫码窗口自动抓 Cookie → 真实校验 → 写钥匙串）；`POST /api/xianyu/logout`（**已有**：删除本机钥匙串 Cookie） | 桌面端页面已实现（含扫码登录、保存/预计过期时间与主动登出） |
| 2 | 会话监控与人工接管（列表筛选 auto/paused/closed、一键暂停/恢复、恢复提示） | `GET /api/sessions`（**已有**，支持 `state`/`limit`）；`GET /api/sessions/{buyer_id}`、`POST .../pause`、`POST .../resume`（已有） | 列表、详情与操作均可用 |
| 3 | 告警与捞人记录（列表、跳转会话） | `GET /api/alerts?kind=&limit=&include_system=`（**已有**，从审计派生 `escalation`/`customization`/`alert`/`system`，含监控告警 `monitor.alert`）；`GET /api/audit?event=...`（已有）；`GET /api/monitor/questions?days=&limit=&item_id=`（**已有**，高频问题只读聚合与规则/商品缺口） | 后端可用；异常识别/议价频率/高频问题已实现（监控只告警不处置） |
| 4 | 设置与审计日志（配置、白名单、频率上限、每日总结时间；审计按时间/类型筛选） | 配置读写走主进程 IPC（不经后端）；审计 `GET /api/audit`（**已有**） | 配置可做；审计已有 |
| 5 | 商品信息与规则管理（商品详情只读；`reply-rules.md` 预览 + 确认重载 + 版本记录；商品资料看板：补充文字、别名、图片发送说明；高频问题分析；看板抓取 P3） | `GET /api/items`、`GET /api/items/{item_id}`（**已有**，404 = 拿不到）、`POST /api/items/{item_id}/sync`、`GET/PUT /api/items/{item_id}/knowledge`、`POST/GET/DELETE /api/items/{item_id}/images[/{image_id}]`、`POST /api/rules/reload`（**已有**，返回新 `sha256`）、`GET /healthz`（已有，返回 `rules_sha256`）、`GET /api/monitor/questions`（已有）、`GET /api/monitor/dashboard`（已有，P3 只读抓取值） | 已实现（含商品资料看板、高频问题分析与看板读取） |
| 6 | 客户档案与每日总结（档案列表、收货标记、人工删除、查看总结/话术库） | `/api/learning/profiles`、`POST .../received`、`DELETE .../{buyer_id}`、`/api/learning/summaries`、`/api/learning/playbook`（**均已有**） | 已实现 |

### 11.6 设置页与密码门
**分组（Tab）**：LLM 配置 / QQ Bot 配置 / 通用配置 / 安全（管理密码）。
字段与后端环境的对应关系见 §12。

交互规则：
- 进入设置页先过密码门：未设密码引导设置（≥6 位、二次确认）；已设密码显示验证框。
- 验证失败提示区分「密码错误」与「已锁定，请 N 秒后重试」；连续失败 5 次锁定 5 分钟（主进程维护）。
- 验证通过后主进程签发 **5 分钟有效、仅存内存**的 session token；渲染进程只放 React state，禁止写 `localStorage`/`sessionStorage`。
- 应用失焦超过 10 分钟或退出设置页：清空 token，回到密码门。
- 保存按钮：请求期间 disabled 并显示「保存中…」；成功后刷新密钥状态（已配置/未配置），清空密码与密钥输入框。
- 密钥字段（LLM API Key、QQ Bot Secret）一律 `type="password"`，**不回显明文**，留空表示不修改。
- 「测试连接」按钮：主进程用 AppID + Secret 调 `QQ_TOKEN_URL`（默认 `https://bots.qq.com/app/getAppAccessToken`）验证，成功提示「连接正常」，失败把错误码翻译为可读文案；该请求不经后端、Secret 不出主进程。
- **QQ 群 Bot 没有独立 Token**：AppSecret 同时用于取 access_token 与回调签名；不要设计「QQ Bot Token」设置项（QQ 频道 Bot 的 Token 模型不在本期范围）。
- 后端未实现的字段（如多供应商每家独立 key 注入）在 UI 上禁用或明确标注「待实现」，禁止让用户误以为已生效；自动回复频率上限已由后端实现，可正常配置。
- 每日总结时间、开学习开关、话术库与客户档案已由后端 `learning` 模块支持（`DAILY_SUMMARY_AT`、`LEARNING_ENABLED` 等，见 §12）；客户档案删除必须由用户在界面里选择后调用 `DELETE /api/learning/profiles/{buyer_id}`，**不做自动清理**。

### 11.7 错误提示与文案
- 统一 Toast；文案映射集中在 `desktop/src/renderer/api/errors.ts`（或同等位置）。
- 示例：`409` → 「该会话当前状态不允许此操作」；`404` → 「未找到该资源」；连接失败 → 「无法连接本地服务，请确认后端已启动」；配置未配置 → 「请先在设置页填写并保存」；密码锁定 → 「已锁定，请 N 秒后重试」。
- 禁止展示后端原始错误码、堆栈、文件路径。

### 11.8 测试与联调
- Vitest + RTL 至少覆盖：`api/client` 超时与错误映射、`stores` 去重/节流、密码门状态机、会话列表与详情渲染、写操作 loading/二次确认。
- 主进程逻辑用 vitest（node 环境）单测：配置读写（mock `safeStorage`）、IPC 白名单、session token 校验、锁定计数。
- 联调：后端用默认 `XIANYU_BACKEND=mock`，通过 `POST /api/simulate/push`（仅 mock 通道可用）注入消息，走完整管线；桌面端 `pnpm dev` 连本地 `127.0.0.1:8000`。
- 提交前：`pnpm lint && pnpm tsc --noEmit && pnpm test` 全过；UI 改动附手动验证路径。

### 11.9 禁止事项（汇总）
- 禁止渲染进程使用 `require` / `import` Node 内置模块。
- 禁止把凭证写进 Zustand、`localStorage`、`sessionStorage`。
- 禁止在渲染进程缓存或回显任何密钥明文。
- 禁止在未校验 session token 的情况下执行配置读写 IPC。
- 禁止在前端硬编码后端地址，统一走配置。
- 禁止跳过 `pnpm lint` / `pnpm tsc --noEmit` / `pnpm test` 提交。
- 禁止调用或伪造 §13.2 未实现的接口。

## 12. 配置与密钥对照（桌面端 ↔ 后端）

存储与注入规则：
- 非敏感配置 → 主进程写入 `userData/config.json`。
- 敏感配置（LLM API Key、QQ Bot Secret、管理密码哈希）→ 主进程用 `safeStorage` 加密后落盘，禁止明文写 `config.json` 或 `.env`。
- 启动 Python 子进程时，主进程把非敏感项 + 解密后的敏感项作为**环境变量**注入，只在内存中传递，不落盘；后端只读环境变量。
- 桌面端不写 `.env`；`.env` 仅用于本地 CLI 调试（见 `service/.env.example`）。
- 渲染进程只能通过 preload 的 `configAPI` 读写配置，且需 session token。

| 设置页字段 | 存储位置 | 后端环境变量 | 后端状态 |
|---|---|---|---|
| LLM Base URL | `config.json` | `LLM_BASE_URL` | 已支持 |
| LLM Model | `config.json` | `LLM_MODEL` | 已支持（默认 `deepseek-flash`） |
| LLM API Key | `safeStorage` | `LLM_API_KEY` | 已支持（单供应商模式） |
| LLM 多供应商 JSON（高级，P2） | `config.json` | `LLM_PROVIDERS_JSON`、`LLM_PROVIDER` | 后端已支持；桌面端已可填写 JSON 与默认激活供应商，**每家的独立 key 注入待做**（`api_key_env` 需走环境变量） |
| LLM 超时 / 附加请求字段（高级） | `config.json` | `LLM_TIMEOUT_SECONDS`、`LLM_EXTRA_BODY` | 已支持（默认对 DeepSeek 关闭思考模式） |
| QQ Bot AppID | `config.json` | `QQ_BOT_APPID` | 已支持（三项全空 = QQ 关闭；半配置 = 启动失败） |
| QQ Bot Secret | `safeStorage` | `QQ_BOT_SECRET` | 已支持（取 token 与回调签名共用，**无独立 Token**） |
| QQ 目标群 openid | `config.json` | `QQ_TARGET_GROUP_OPENID` | 已支持 |
| 管理员白名单（成员 openid） | `config.json` | `QQ_ADMIN_USER_IDS`、`QQ_ALLOW_ALL_GROUP_MEMBERS` | 已支持；默认白名单留空拒绝指令，开启免白名单后群内 `@` 即可用 |
| QQ 发送 / 鉴权高级项 | `config.json` | `QQ_API_BASE`、`QQ_TOKEN_URL`、`QQ_TOKEN_REFRESH_MARGIN_SECONDS`、`QQ_MAX_SEND_ATTEMPTS`、`QQ_SEND_TIMEOUT_SECONDS`、`QQ_NOTIFY_TEXT_LIMIT` | 已支持（默认值可用） |
| QQ 事件接入（WebSocket） | `config.json` | `QQ_WS_ENABLED`、`QQ_WS_URL`、`QQ_WS_INTENTS` | 已支持（无公网时推荐） |
| QQ 自然语言指令 | `config.json` | `QQ_NL_ENABLED`、`QQ_NL_CONFIRM_TTL_SECONDS` | 已支持（默认关闭，有 LLM 成本） |
| QQ 群答疑（可选带买家上下文） | `config.json` | `QQ_CHAT_ENABLED`、`QQ_CHAT_MAX_CHARS`、`QQ_CHAT_MIN_INTERVAL_SECONDS`、`QQ_CHAT_GROUP_PER_MINUTE`、`QQ_CHAT_CONTEXT_ENABLED` | 已支持（默认关闭） |
| 会话后端（memory / redis） | `config.json` | `SESSION_BACKEND` | 已支持 |
| 会话历史条数 | `config.json` | `SESSION_HISTORY_LIMIT` | 已支持（默认 10） |
| Redis URL | `config.json` | `REDIS_URL` | 已支持（`SESSION_BACKEND=redis` 时生效） |
| 闲鱼通道（mock / pyxianyu） | `config.json` | `XIANYU_BACKEND` | 已支持 |
| 自动回复频率上限（条/分钟） | `config.json` | `AUTO_REPLY_RATE_LIMIT_PER_MINUTE` | 已支持（默认 0 = 不限制；滑动窗口，超限只记录并审计 `reply.skipped`，不发送） |
| 闲鱼登录态预计有效期（小时） | `config.json` | `XIANYU_COOKIE_TTL_HOURS` | 已支持（默认 24；仅按保存时间估算界面提示，不是平台权威值） |
| 看板抓取（P3，`@experimental`） | `config.json` | `DASHBOARD_ENABLED`、`DASHBOARD_URL`、`DASHBOARD_TIMEOUT_SECONDS`、`DASHBOARD_HEADLESS` | 已支持（默认关闭；独立进程只读，数值为抓取值） |
| 每日总结触发时间 | `config.json` | `DAILY_SUMMARY_AT` | 已支持（默认 `23:30`，本地时间 `HH:MM`） |
| 学习 / 话术库 / 客户档案 | `config.json` | `LEARNING_ENABLED`、`LEARNING_DATA_DIR`、`PLAYBOOK_MAX_ENTRIES`、`PLAYBOOK_INJECT_CHARS` | 已支持；数据只落本地 `service/data/learning/`（不进仓库） |
| 回复长度上限（高级） | `config.json` | `MAX_REPLY_CHARS` | 已支持（默认 200） |
| 拟人化打字节奏 | `config.json` | `HUMANLIKE_TYPING_ENABLED`、`HUMANLIKE_MS_PER_CHAR`、`HUMANLIKE_MIN_DELAY_MS`、`HUMANLIKE_MAX_DELAY_MS` | 已支持（默认开启，400–4000 ms 钳制） |
| 商品资料库目录（开发者） | `config.json` | `ITEMS_DATA_DIR` | 已支持（默认 `service/data/items/`，打包态落 `userData/data/items/`） |
| 审计日志路径（开发者） | `config.json` | `AUDIT_LOG_PATH` | 已支持 |
| 回复规则路径（开发者） | `config.json` | `REPLY_RULES_PATH` | 已支持（默认 `agent/reply-rules.md`） |

## 13. 前后端接口对照

### 13.1 已实现接口（`service/main.py`，以 `/docs` 为准）
| 方法 | 路径 | 用途 | 桌面端用途 |
|---|---|---|---|
| GET | `/healthz` | 健康检查（规则 sha、会话后端、通道、激活供应商、`qq_configured`、`learning_enabled`） | 启动探活、规则版本展示 |
| GET | `/api/llm/providers` | 各供应商状态（active / failures / last_error） | 设置页 LLM 状态 |
| POST | `/api/llm/switch` | 运行时切换供应商（404 = 未知名称） | 设置页切换 |
| GET | `/api/qq/status` | QQ 配置 / 白名单 / WS 开关与连接状态（`ws_connected`、`last_ws_event_at`、`last_ws_error`） | 设置页 QQ 状态、排障 |
| POST | `/api/qq/events` | QQ webhook 事件入口：op=13 返回 `{plain_token, signature}`（Ed25519）；事件推送校验 `X-Signature-Ed25519`/`X-Signature-Timestamp`，失败 401 | 备用接入方式（本地推荐 WebSocket） |
| GET | `/api/xianyu/status` | 通道后端/连接状态 + 登录态（`cookie_configured`、`unb_masked`、`auth_detail`、`saved_at`、`expires_at`） | 登录态页 |
| POST | `/api/xianyu/login` | 提交浏览器 Cookie：格式校验 + 真实 `get_token()` 验证 → 通过才写系统钥匙串并记录保存/预计过期时间；真实通道会尝试重连（`channel_reconnected`），Cookie 不回显 | 登录态页 |
| POST | `/api/xianyu/logout` | 删除本机系统钥匙串中的闲鱼 Cookie 与登录态元数据；真实通道会断开连接 | 登录态页 |
| GET | `/api/items` | 已抓取/已登记的本地商品资料清单（含是否录文字、别名、图片数） | 商品资料看板 |
| GET | `/api/items/{item_id}` | 商品详情只读（404 = 通道拿不到；命中时自动入本地商品清单） | 商品信息页 |
| POST | `/api/items/{item_id}/sync` | 主动从闲鱼通道拉取商品快照并更新本地资料（保留已有文字与图片） | 商品资料看板 |
| GET / PUT | `/api/items/{item_id}/knowledge` | 读取/保存商品补充文字资料（`notes.md`）与防串货识别别名（`aliases`） | 商品资料看板 |
| POST / GET / DELETE | `/api/items/{item_id}/images[/{image_id}]` | 上传商品图片与发送说明（base64）、预览与删除；Agent 命中说明后经发图端口发送 | 商品资料看板 |
| POST | `/api/rules/reload` | 重新加载 `agent/reply-rules.md` 并返回 `sha256`/`loaded_at`（下一次生成即生效） | 规则管理页 |
| POST | `/api/simulate/inbound` | 直接处理一条假消息（仅 mock） | 仅开发联调 |
| POST | `/api/simulate/push` | 入队假消息，走后台 worker（仅 mock） | 仅开发联调 |
| GET | `/api/sessions?state=&q=&limit=` | 会话列表（`state` 过滤、`q` 关键词搜索昵称/ID/商品/消息；`count` 为总数、`sessions` 按 `updated_at` 倒序并受 `limit` 截断，含最近一条摘要） | 会话监控列表与搜索 |
| GET | `/api/sessions/{buyer_id}` | 单会话详情（状态、暂停原因、昵称、关联商品、最近消息及 `rich_messages` 富消息） | 会话详情与图片预览 |
| POST | `/api/sessions/{buyer_id}/pause` | 暂停自动回复（409 = 状态冲突） | 一键暂停 |
| POST | `/api/sessions/{buyer_id}/resume` | 恢复并返回最近历史（409 = 非 paused） | 一键恢复 |
| GET | `/api/audit?limit=&event=&buyer_id=` | 审计查询（时间倒序；`event` 精确匹配，`buyer_id` 匹配 `target`/`actor`；`count` 为总数） | 告警 / 审计页 |
| GET | `/api/alerts?limit=&kind=&include_system=` | 捞人/告警记录（从审计派生：`escalation`/`customization`/`alert`/`system`；`monitor.alert` 归入 `alert`；时间倒序；`count` 为过滤后总数，默认不含 `system`） | 告警与捞人页 |
| GET | `/api/monitor/questions?days=&limit=&item_id=` | 高频问题只读聚合：从本地互动流水统计 buyer 提问，按主题检查 `reply-rules.md` 与（可选）商品详情覆盖缺口；`days` ≤ 30、`limit` ≤ 100；`item_found=false` 表示通道拿不到商品详情 | 经营分析 / 规则缺口排查（只读，不写数据、不触发处置） |
| GET | `/api/monitor/dashboard` | 鱼小铺看板只读抓取（P3，`@experimental`）：独立进程运行；未启用/未配置/失败返回 `ok=false` 与可读原因；数值为抓取值，非官方 API | 商品与规则页「读取看板」 |
| GET | `/api/learning/profiles?q=` | 客户档案列表（支持 `q` 搜索昵称/ID/商品/要点/订单；含 `received_at`、`days_since_received`、`deletable`、关联商品/订单/图片计数） | 客户档案 / 搜索与清理提示 |
| GET | `/api/learning/profiles/{buyer_id}/record` | 单个客户完整看板记录（聚合档案、完整聊天记录 `chats/*.jsonl`、关联商品、订单/定制记录与全部图片） | 客户完整记录看板 |
| POST | `/api/learning/profiles/{buyer_id}/received` | 人工标记「已确认收货」 | 客户档案 |
| DELETE | `/api/learning/profiles/{buyer_id}` | 删除客户档案（404 = 不存在；**删除由人工触发**） | 客户档案清理 |
| GET | `/api/learning/summaries` | 历史每日总结（`limit`） | 总结查看 |
| POST | `/api/learning/summarize` | 立即跑一次每日总结（运维 / 联调） | 仅运维 |
| GET | `/api/learning/playbook` | 当前话术库 | 规则 / 话术管理 |

### 13.2 待补接口（实现前前端不得调用或伪造）
| 建议接口 | 用途 | 依赖页面 | 备注 |
|---|---|---|---|
| （暂无） | — | — | 原列出的 QQ webhook Ed25519 签名校验（op=13 与请求验签）与闲鱼 Cookie 过期时间/登出均已实现，见 §13.1 |

### 13.3 规则
- `/api/simulate/*` 仅用于开发联调（且只在 `XIANYU_BACKEND=mock` 时可用），生产 UI 不得依赖。
- 接口新增/变更必须：后端实现 + pytest → 更新本节 → 前端更新 `shared/` 类型 + vitest。
- 错误码约定：`409` 状态冲突、`404` 未知资源/供应商、`401/403` 仅用于未来鉴权；前端按 §11.7 映射文案。
- 前端类型与 `/docs` 不一致时，以 `/docs` 为准并修前端；如需自动生成类型（`openapi-typescript` 等）须先按 §7.2 确认依赖。