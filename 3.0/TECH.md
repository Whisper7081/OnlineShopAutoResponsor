# TECH.md — 3.0 技术架构与 AstrBot 改造规格

本文描述 `3.0/` 的技术栈、模块分层、现有骨架，以及 **AstrBot 风格 Agent 驱动架构** 的 4 个最小补齐模块与 3 阶段落地方案。运行结构与历史细节亦见 [`docs/architecture.md`](docs/architecture.md)。

## 1. 技术栈

| 层级 | 技术选型 |
|---|---|
| 后端 (`service/`) | Python 3.11+、FastAPI、Uvicorn、uv、pytest、ruff、mypy |
| 桌面端 (`desktop/`) | Electron、React、TypeScript、Vite、pnpm、Zustand、Tailwind |
| 会话存储 (`session/`) | Memory / Redis（可配置） |
| 个人微信 PC (`wechat_pc/`) | 本机微信 4.x 本地库读取 + UIA/OCR 驱动与发信节流风控 |
| 安全托管 | Electron `safeStorage` → 子进程环境变量 → FastAPI 只读 env |

## 2. 现有分层与依赖规则

```text
desktop/ (Electron Renderer ──typed preload── Electron Main + safeStorage)
    │ localhost HTTP (FastAPI /docs 契约)
    ▼
service/main.py (运行期组装 / 路由 / 生命周期)
    ├── xianyu/      闲鱼适配 (mock / pyxianyu)          ─┐
    ├── qq/          QQ 官方 Bot (WS / Webhook)            ├─ 严禁直接 import agent/
    ├── wecom/       企业微信 (WS / Webhook / 加解密)      │  一律通过 core/ 协议衔接
    ├── wechat/      个人微信目标、通知与指令路由          │
    ├── wechat_pc/   本机微信 4.x 驱动与风控              ─┘
    ├── core/        跨层协议：channel / commands / dispatcher / audit / notify / reply_report
    ├── session/     状态机 (auto / paused / closed) 与存储
    ├── agent/       providers / llm / rules / guard / intent / ratelimit / context / chat
    ├── learning/    本地复盘、Playbook 与买家记录
    └── monitor/     告警与问题聚合
```

## 3. AstrBot 风格 Agent 驱动架构：4 个最小补齐模块

### 模块 1：统一寻址 UMO + `AdapterManager`（`service/core/`）
- 在 `core/channel.py` 的 `ChannelEvent` 上新增属性：`umo: str`。
  - 格式示例：`xianyu_shop1:buyer:<buyer_id>`、`wechat_main:room:<room_id>`、`qq_bot:group:<openid>`、`wecom_main:chat:<chat_id>`。
- 新增轻量 `AdapterManager`（实例注册表）：
  - 管理各平台实例的启停与健康状态 `health()`；
  - 统一接收各适配器入站并标准化为 `ChannelEvent(umo=...)`；
  - 提供按 `umo` 主动出站接口 `send_by_umo(umo, payload)`；
  - 汇总各适配器声明的配置 `config_schema()`。

### 模块 2：统一消息管线 Unified Pipeline（`service/core/` + `service/pipeline.py`）
所有渠道入站消息共用**同一条**流水线，禁止各渠道自写分支：
1. **前置硬规则闸门**：`event_id` 幂等去重 → 白名单/管理员校验 → `ratelimit.SlidingWindowLimiter` 限流 → 会话状态校验（`closed` 丢弃 / `paused` 只记录绝不自动回复）。
2. **指令优先**：命中 `core/commands.py` 运营指令（`pause` / `resume` / `reply` / `status` / `note` / `copysend` / `takeover` / `help`）直接交给 `CommandDispatcher`，共享接管锁互斥，执行后直达发送与审计。
3. **Agent 运行器**：未被拦截的非指令消息交给受控 Tool-Calling Agent，传入 `umo`、会话历史、商品上下文与注入的 `AgentTool[]`。
4. **后置硬护栏**：所有对外输出**强制**经过 `agent/guard.py:check_reply()`（禁乱报价、禁交期承诺、禁站外引流）；不通过则拦截并降级人工接管。
5. **发送 + 审计 + 轨迹**：通过 `AdapterManager.send_by_umo()` 发回原 `umo`，写入 `AuditSink`、`AgentTrace`，并触发 `ReplyReporter` 旁路汇报。

### 模块 3：受控 Tool-Calling Agent（`service/agent/` + `service/core/` 协议）
在 `core/` 定义 `AgentTool` 与 `AgentTrace` 协议；在 `agent/` 将现有单轮问答升级为带白名单工具与步数上限 `MAX_STEPS` 的轻量循环：

```text
system_prompt = load(agent/reply-rules.md) + item_context
for step in range(1, MAX_STEPS + 1):
    decision = llm.step(messages, whitelist_tools)
    if decision.is_tool_call:
        assert decision.name in whitelist_tools
        obs = await execute_tool(decision)   # 写入类强制写审计
        trace.record(step, decision, obs)
        messages.append(obs)
    else:
        return CandidateReply(text=decision.text, trace=trace)
# 超步数 / 异常 / 低置信度 → 强制转人工兜底
return await escalate(reason="max_steps_or_error", trace=trace)
```

**白名单工具清单**：

| 分类 | 工具名 | 说明与约束 |
|---|---|---|
| 只读 | `get_item_knowledge(item_id)` | 查询 `items_kb.py` 商品知识库 |
| 只读 | `get_buyer_context(buyer_id)` | 读取买家历史会话与学习档案 |
| 只读 | `search_reply_rules(query)` | 检索 `reply-rules.md` 命中条款 |
| 写入/协作 | `save_customer_note(text)` | 记录客户备注，**强制写审计** |
| 写入/协作 | `extract_order_draft(fields)` | 提取订单草稿（不编造缺失字段），**强制写审计** |
| 写入/协作 | `request_human_takeover(reason)` | 触发 `Notifier` 捞人通知并自动将当前会话置为 `paused`，**强制写审计** |

### 模块 4：配置 Schema 驱动桌面端（FastAPI + `desktop/`）
- **后端声明 Schema**：每个适配器与 Agent 声明自己的配置项元数据（字段名、类型、默认值、描述、`is_secret` 是否密钥）。
- **计划契约接口**（以最终 FastAPI `/docs` 为准，前端须在后端实现验证后再对接）：
  - `GET /api/adapters/schemas`：返回全部适配器/Agent 配置 Schema
  - `GET /api/adapters` / `POST /api/adapters/{id}/toggle`：实例列表、健康状态与启停
  - `GET /api/sessions/{umo}/traces`：按会话 `umo` 查询 Agent 运行轨迹
- **桌面端新增两类核心视图**：
  1. **通用接入配置页**：依据 Schema 动态渲染表单，不再每新增渠道硬写一套 Tab 与 IPC；`is_secret=true` 字段仍只走 Electron `safeStorage`。
  2. **Agent 运行轨迹面板**：在会话详情页按时间轴展示命中规则、工具调用链与摘要、是否被 `guard.py` 拦截及转人工原因。

## 4. 分阶段实施路线

1. **阶段 1（后端最小闭环）**：在 `core/` 补齐 `umo`、`AdapterManager`、`Pipeline` 与 `AgentTool` / `AgentTrace` 协议；在 `agent/` 落地受控 Tool-Calling 循环，用 `mock` 通道跑通离线测试。
2. **阶段 2（多平台收拢）**：将 `xianyu`、`qq`、`wecom`、`wechat` 挂入 `AdapterManager`，按 `umo` 统一路由入站与出站。
3. **阶段 3（桌面端对接）**：按 FastAPI `/docs` 更新前端共享类型，接入 Schema 驱动配置表单与 Agent 轨迹面板。

## 5. 测试与质量门禁

```bash
# 后端
cd 3.0/service
uv run ruff check .
uv run mypy .
uv run pytest

# 桌面端
cd 3.0/desktop
pnpm lint
pnpm tsc --noEmit
pnpm test
```

新增架构模块须补齐对应的离线单元测试：
- `umo` 解析与 `AdapterManager` 启停/出站路由；
- `Pipeline` 硬拦截顺序（幂等 → 限流 → `paused` → 指令优先 → Agent → 护栏）；
- Tool-Calling 循环白名单校验、步数上限超限兜底与 `request_human_takeover` 自动 `pause`；
- 写入类工具审计落盘与脱敏校验。

## 闲鱼商品与历史同步补齐（2026-12-31）

- 适配层新增 ManagedLive 与受控历史 RPC，商品列表最多 5 页/100 件，会话最多 20 个、每会话 60 条；未知平台字段保持缺省。
- 应用层 XianyuSync 负责启动、重试、120 秒总超时、逐项保存、部分失败进度和审计；同类并发调用共享任务，登出/换号取消旧任务。
- 历史直接导入会话与学习库，保留 paused/closed，不调用 Agent；与实时入站共用去重锁。适配层继续不依赖 agent。
- 桌面端按新增后端契约展示进度、同步入口与失败提示。真实账号协议与数据完整性需本机验收。
