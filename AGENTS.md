# AGENTS.md — xianyu-custom-agent 工作约定

> 本文件融合了两份约定：**通用工作约定**（理解任务、实现与协作、来源与数据、审查与反馈、验证与交付、沟通，见 §4）与**项目约定**（项目上下文、技术栈、代码硬性规则、架构约束、权限分层，见 §1–§3、§5–§9），并按维护者要求补充了**仓库与交付流程**（提交、推送、Issue、日志，见 §10）。
> 两份约定冲突时，以限制更严、指向更具体的一条为准：项目硬性规则（§5–§7）优先于通用建议；§10 的仓库流程与 §7 权限分层同等强制。

## 1. 项目概述
- **项目名称**：xianyu-custom-agent
- **一句话描述**：Electron 桌面端 Agent，自动监听闲鱼网页版客服消息，理解商品信息并自动回复，识别定制订单并转发 QQ 群，监控异常并每日总结，支持真人接管与恢复。
- **核心链路**：闲鱼消息 → 会话状态机 → Agent 决策 → 自动回复 / 捞人 / 告警 → QQ 群通知
- **仓库结构**：
  - `desktop/` — Electron + React + TypeScript 桌面壳
  - `service/` — Python 后端服务
  - `service/xianyu/` — 闲鱼消息与商品信息适配层（基于 pyxianyu）
  - `service/agent/` — LLM 调用、reply-rules 加载、意图分类
  - `service/session/` — 会话状态机（auto / paused / closed）
  - `service/qq/` — QQ 官方 Bot API 封装与群指令解析
  - `service/monitor/` — 异常识别、每日总结、看板抓取（experimental）
  - `agent/reply-rules.md` — 客服运行时回复规则，由 Python 加载为 system prompt
  - `docs/` — 架构与接入说明
  - `scripts/` — 本地工具脚本（如沙箱推送 `push_with_gcm.ps1`）
  - `日志.md` — 交付与问题解决日志（每次交付/修复追加一条，见 §10）

## 2. 技术栈（精确版本）
- **桌面端**：Electron + React 18 + TypeScript 5.x（strict）
- **后端**：Python 3.11+，FastAPI，Pydantic v2
- **闲鱼通道**：`pyxianyu`（WebSocket 私信协议 + 商品详情，需 Cookie 登录态）
- **会话状态**：Redis（会话状态 + paused 期间消息缓冲）
- **LLM**：OpenAI 兼容 API（DeepSeek / OpenAI 均可）
- **QQ 通知**：QQ 官方 Bot API（`POST /v2/groups/{group_openid}/messages`）
- **看板抓取（二期）**：Playwright（鱼小铺数据看板页面）
- **包管理**：桌面端 `pnpm`，后端 `uv`
- **测试**：后端 `pytest`，桌面端 `vitest`

## 3. 常用命令
| 用途 | 命令 |
|------|------|
| 安装后端依赖 | `cd service && uv sync` |
| 启动后端 | `cd service && uv run uvicorn main:app --reload --port 8000` |
| 安装桌面依赖 | `cd desktop && pnpm install` |
| 启动桌面端 | `cd desktop && pnpm dev` |
| 后端测试 | `cd service && uv run pytest` |
| 后端 lint | `cd service && uv run ruff check .` |
| 后端类型检查 | `cd service && uv run mypy .` |
| 桌面端类型检查 | `cd desktop && pnpm tsc --noEmit` |
| 桌面端 lint | `cd desktop && pnpm lint` |
| 查看改动 | `git status --short && git diff` |
| 本地提交（审查通过后） | `git add -A && git commit -m "<type>: <摘要>"` |
| 推送到远端（须先询问维护者） | `git push origin main` |
| 沙箱内推送（凭据来自凭据管理器，脚本不含 token） | `scripts\push_with_gcm.cmd` |

**提交前必须通过**：`uv run ruff check . && uv run mypy . && uv run pytest`（后端）；`pnpm lint && pnpm tsc --noEmit`（桌面端）。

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

### 4.3 来源与数据
- 让关键来源和核对依据可追溯。按实际证据记录来源定位、原文留存、机器校验和人工审核的进度。缺失、未核实或不支持的内容保留原有状态。
- 将测试数据与真实数据隔离。审核状态依据实际记录填写。
- 凭据、个人信息和敏感日志留在版本库之外，交付前检查是否误带（Cookie / AppSecret / AppID / API Key 的存放要求见 §5.1、§5.3）。
- 闲鱼、QQ、看板数据的取用边界见 §5.6：核心链路只依赖消息通道与本地数据库，不虚构官方接口能力。

### 4.4 审查与反馈
- 先检查实际产物是否解决用户的问题，再检查细节。结论限定在已审范围，整体结论要有整体证据。
- 收到反馈时先弄清问题及相关内容原本承担的作用，再决定如何调整。借鉴已有做法时先理解它为何有效。发现判断有误就明确更正。
- 遇到 lint / 类型 / 测试失败，修复后再继续，禁止注释掉失败检查（见 §9）。

### 4.5 验证与交付
- 运行与改动直接相关的检查，根据实际使用入口验证结果。分别记录本地检查、集成验证和最终验收的完成情况。
- 交付时说清已完成的内容、实际验证结果、仍待处理的问题和复现方法。按需记录团队下一次能复用的操作步骤。
- 提交前跑通 §3 的检查；未运行测试不得声称任务完成（§7.3）。
- 每次交付或解决完一个问题：先向 `日志.md` 追加一条记录（做了什么、验证结果、遗留项），再询问维护者是否需要 `git push`；未获确认不得推送远端，本地 commit 也应在审查通过后进行（见 §10）。

### 4.6 沟通
- 回复用自然、具体、简洁的语言，保留执行所需的细节和限制。发送前核对答复是否回应了用户的目标，判断是否有证据支持。

## 5. 代码硬性规则

### 5.1 Python
- 禁止裸 `except:`，必须捕获具体异常。
- 所有对外函数必须有类型标注，Pydantic 模型用于所有跨层数据结构。
- 禁止在业务代码中硬编码 Cookie、AppSecret、AppID、API Key，全部走环境变量或系统钥匙串。

### 5.2 TypeScript / React
- 禁止 `any`，不确定用 `unknown` 并收窄。
- 只使用函数组件 + Hooks，禁止 class 组件。
- 组件文件 PascalCase，工具函数 camelCase。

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

### 5.7 QQ 群指令
- 支持指令：`resume {buyer_id}`、`pause {buyer_id}`、`status {buyer_id}`
- 指令发送者必须在 `QQ_ADMIN_USER_IDS` 白名单中，否则忽略并告警。
- `resume` 后 Agent 回复必须引用最近一条真人回复的内容作为口径基准。
- 群消息发送失败必须记录审计日志，不自动重试超过 3 次。

### 5.8 依赖管理
- 未经确认，不得新增或删除依赖。
- 禁止引入与 `pyxianyu` 功能重叠的闲鱼第三方库。
- 禁止使用第三方逆向 QQ 协议。

## 6. 架构约束
- **单向依赖**：`desktop/` 只通过 FastAPI 接口与 `service/` 通信，禁止桌面端直接调用闲鱼或 QQ API。
- **适配层隔离**：`service/xianyu/` 和 `service/qq/` 不得导入 `service/agent/`。
- **会话状态机**：Agent 每次生成回复前必须检查会话状态，`paused` 直接跳过。
- **审计日志**：所有写操作（自动回复、QQ 群发送、状态切换、告警）必须落审计日志，包含时间、msg_id、内容摘要、结果。
- **人工接管**：桌面端必须提供“暂停自动回复”开关，开启后 Agent 只记录不回复。

## 7. 权限分层

### 7.1 自动执行
- 读取文件、搜索代码、运行 lint / 类型检查 / 测试
- 在 `service/` 和 `desktop/` 内创建或修改普通业务代码
- 运行本地开发服务器

### 7.2 确认后执行
- 安装或删除依赖
- 修改 `agent/reply-rules.md`
- 修改 `service/xianyu/` 适配层、`service/session/` 状态机或 QQ Bot 封装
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

## 8. 编码风格
- Python：ruff 默认规则，行宽 100，双引号。
- TypeScript：2 空格缩进，单引号，Prettier 管理格式。
- 提交信息遵循 Conventional Commits：`feat:`、`fix:`、`refactor:`。

## 9. 异常处理
- 需求不明确先提问，不自行假设业务承诺（价格、交期、退款责任）。
- 改动范围最小化，禁止顺手重构无关代码。
- 遇到 lint / 类型 / 测试失败，修复后再继续，禁止注释掉失败检查。
- 无法访问 GitHub（本机 TLS 拦截）时不静默跳过：按 §10 的降级办法留好记录，并在交付说明中告知维护者。

## 10. 仓库与交付流程

- **远端仓库**：<https://github.com/Whisper7081/OnlineShopAutoResponsor>，默认分支 `main`。
- **提交节奏**：本地改动 → 维护者审查 → 按意见修订 → `git commit` → 询问是否 `git push`。每次交付、修复完问题都要单独询问一次，未获同意不得推送远端。
- **推送方式**：本机沙箱内 git 的 credential helper 不可用（必经 msys `sh.exe`，被沙箱管道限制阻断），统一用 `scripts\push_with_gcm.cmd`（内部调用 `scripts/push_with_gcm.ps1`）推送：脚本从 Windows 凭据管理器读取 PAT，经 `http.extraHeader` 认证，自身不含任何密钥；网络不稳定时脚本会重试。
- **分支与 PR**：`main` 应开启分支保护（必须 review、禁止 force push）；功能与修复走 `feat/*`、`fix/*` 分支并提交 PR，合并前经维护者审查。不得改写他人提交。
- **同步先于改动**：动代码前先把本地同步到远端最新（`git pull --rebase` 或 merge），保留他人已有改动；冲突按原意合并，不静默丢弃。
- **提交信息**：遵循 Conventional Commits（§8），一次提交只做一件事；关联 Issue 用 `Fixes #N`。
- **Issue 流程**：发现缺陷、需求或风险 → 先在 GitHub Issues 建单（标题、现象、最小复现、影响范围、建议方案、关联 commit/PR），修复后链接并关闭；Issue 正文不留密钥与个人信息。
- **本机网络受限的降级**：本机访问 GitHub 的 TLS 被中间人拦截（见 `docs/development-plan.md` §7.2），`git ls-remote` / `git push` 可能失败。此时把 Issue 草稿与推送待办写进 `日志.md`，在交付说明中明确告知维护者，由维护者在沙箱外代为推送或补录 Issue；如需临时调整 TLS 或代理设置，先与维护者确认并记录。
- **日志**：每次交付、修复问题向 `日志.md` 追加一条（日期、类型、范围、改动、验证、遗留、commit/push 状态、关联 Issue），只追加不覆盖历史。
- **权限边界**：仓库只接受 contributor 的改动；非 contributor 不得直接提交或覆盖既有代码（含强推、`git reset --hard` 后强推、整文件覆盖式重写）。agent 作为 contributor 仍须经维护者审查。
- **凭据**：GitHub 凭据只走系统凭据管理器，不得写入仓库、提交信息、日志或对话内容。
