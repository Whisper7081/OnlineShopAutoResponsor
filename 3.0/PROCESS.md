# PROCESS.md — 3.0 开发进度

`3.0/` 是唯一活跃开发工作区。规则见 [`AGENTS.md`](AGENTS.md)，领域知识见 [`KNOWLEDGE.md`](KNOWLEDGE.md)，技术与 AstrBot 架构规格见 [`TECH.md`](TECH.md)。

## 1. 已实现能力

### 客服主链路与 Agent 基础
- 闲鱼消息接入（`service/xianyu/`：`mock` / `pyxianyu`）。
- 会话状态机（`service/session/`：`auto` / `paused` / `closed`，支持内存与 Redis）。
- Agent 基础组件（`service/agent/`）：`providers.py`、`llm.py`、`rules.py`（加载 `agent/reply-rules.md`）、`guard.py`（输出护栏）、`intent.py`、`ratelimit.py`、`context.py`、`chat.py`。
- 消息管线（`service/pipeline.py`）：幂等去重 → 状态校验 → 定制话术 → 生成 → 护栏 → 发送 + 审计。

### 多渠道适配与防冲突
- **核心统一抽象（`service/core/`）**：`channel.py`（`ChannelEvent`、`ChannelAttachment`、`ChannelProfile`）、`commands.py`、`dispatcher.py`、`audit.py`、`notify.py`、`reply_report.py`。
- **QQ 官方 Bot（`service/qq/`）**：WS / Webhook 接入、指令派发（`pause` / `resume` / `status` / `reply` / `note` / `copysend` / `takeover` / `help`）、群答疑与通知。
- **企业微信（`service/wecom/`）**：智能机器人 WS 长连接、群机器人 Webhook、主动推送与图片通知、回调加解密与验签。
- **个人微信（`service/wechat/` + `service/wechat_pc/`）**：
  - 网页版 Wechaty 桥接及依赖已删除退役。
  - 通知目标（`room:` / `contact:`）、发送白名单、共享接管互斥锁、入站指令路由与 `CompositeNotifier` 已实现。
  - 本机微信 4.x 适配器骨架 `service/wechat_pc/`（DB 轮询入站、UIA/OCR 出站、风控与节流模块）已落地。
- **旁路汇报**：`ReplyReporter` 默认按 `REPLY_REPORT_WINDOW_SECONDS=60` 窗口合并汇报至 QQ 群。

### 桌面端与打包（2026-12-20）
- 统一设计令牌与 `components/ui/` 基础组件；重做应用外壳、路由级 `ErrorBoundary`、404 页。
- 统一 8 个业务页面布局、表格、空态与加载态；设置页补齐个人微信自然语言指令与回复汇报窗口配置；移除已下线的 `/api/wechat/logout` 调用。
- 已完成 `service/dist/backend` 与 Windows 安装包 `desktop/release/xianyu-custom-agent-setup-0.1.0-x64.exe`（约 149.7 MB）构建。

### 桌面端身份验证与通用接入交互（2026-12-25）
- 身份验证升级为应用级密码门：打开软件即验证，验证通过后本次运行持续有效；连续 3 次错误后按 5 / 10 / 15 分钟阶梯锁定，锁定状态持久化到 `safeStorage`。首次设置必须填写找回问题与答案，忘记密码可通过回答预设问题重置；受信任设备可在登录时勾选“记住此设备”实现下次自动登录，可在「系统设置 → 安全」管理或关闭。
- 通用接入面板中 `select` 字段改为按钮 + 模式快捷列表，`string` 字段改为按钮 + 就地输入并保存；保存经受限 IPC 白名单写入 `ConfigStore` / `safeStorage`，闲鱼 Cookie 交后端校验后写入系统钥匙串，密钥不回显。

### 桌面端 LLM 供应商自动获取模型（2026-12-25）
- 「系统设置 → LLM 配置」的多供应商卡片在模型字段旁新增“获取模型”按钮：经受限 IPC `config:fetch-provider-models` 由主进程请求供应商 OpenAI 兼容 `GET {base_url}/models`，返回的模型列表以下拉方式回填 `model`。草稿 Key 优先，未填写时使用 `safeStorage` 中已保存的对应 `api_key_env` 密钥（缺失回退单供应商 `LLM_API_KEY`）；密钥不返回渲染层、不写日志，错误信息不回显密钥；服务不支持 `/models` 时仍可手动填写模型名。

## 2. 规划中：AstrBot 风格 Agent 驱动架构

基于现有 `core/channel.py` 与 `agent/`（已具备约 60% 骨架），分 3 阶段补齐 4 个最小模块（详细设计见 [`TECH.md`](TECH.md)）：

| 阶段 | 目标 | 关键交付 | 状态 |
|---|---|---|---|
| **阶段 1** | 后端最小闭环 | `core/` 补 `umo`、`AdapterManager`、`UnifiedPipeline`、`AgentTool` / `AgentTrace` 协议；`agent/tooling.py` 落地受控 Tool-Calling 循环（白名单 + 最大步数 + 写工具审计），已通过 `mock` 离线测试。 | 已完成 |
| **阶段 2** | 多平台收拢 | `core/channel_adapters.py` 将 `xianyu` / `qq` / `wecom` / `wechat` 挂入 `AdapterManager`，并在 `main.py` 暴露 `/api/adapters/schemas`、`/api/adapters`、`/api/adapters/{id}/toggle`、`/api/sessions/{umo}/traces`。 | 已完成 |
| **阶段 3** | 桌面端对接 | 已同步 `shared/api.ts` 与 `api/adapters.ts`，新增 Schema 驱动 `AdapterSchemaPanel`（接入设置页「通用接入」Tab）与会话内 `AgentTracePanel`（接入 `SessionDetail`），通过 `tsc`、`eslint` 与单测。 | 已完成 |
| **P0-1** | AdapterManager 真实接线（出站白名单 + 入站启停） | 新增 `adapter_wiring.py`（`make_qq_send` / `make_wecom_send` / `make_wechat_send` 白名单出站与 `BackgroundTaskSlot`）；`WecomGateway.reopen()` 与 `WecomRuntime.stop_inbound()` 支持启停重开；`main.py` 将 4 个渠道的入站任务与出站发送统一接入 `AdapterManager`。局限：个人微信仅按配置原文匹配（ID 或群名），不做别名解析（Webhook 启停门禁已在 P0-2 补齐）。 | 已完成 |
| **P0-2** | UnifiedPipeline 真实接入与 Webhook 停止门禁 | `AdapterManager.is_running()` 与 `UnifiedPipeline._check_adapter_running()` / `dispatch_channel()` 落地 Step 0 适配器停止门禁（不污染去重窗口、写 `pipeline.adapter_stopped` 审计）；新增 `SingleTurnAgentRunner` 供未开 Tool-Calling 时装配；QQ（WS + Webhook）、企微（WS + HTTP 回调）与个人微信入站全部接入 `app.state.unified_pipeline`，停止后 webhook/回调均被门禁拦截（QQ `op=13` 校验不受影响）。 | 已完成 |
| **P0-3** | 原生 OpenAI `tools`/`tool_calls` 与并行只读工具 | `agent/llm.py` 新增 `LLMToolsUnsupportedError`、`RawToolCall`、`ToolCompletion`、`ToolCapableLLMClient` 与 `HttpLLMClient.complete_with_tools()`；`agent/providers.py` 新增多供应商 `complete_with_tools` 故障转移；`core/agent.py` 新增 `ToolCall.call_id`；`agent/tooling.py` 支持多工具并发只读执行（`asyncio.gather`）与写入工具串行短路审计；`agent/llm_tool_model.py` 新增 `tool_spec_to_openai()`，优先原生 FC 并在不支持时自动回退 Prompt JSON。 | 已完成 |
| **P0-4** | `TraceStore` 持久化落盘（P0 收口） | `core/agent.py` 新增 `JsonlTraceStore`（按行追加 JSON、懒加载恢复、容错损坏行、按 `umo` 容量裁剪）；`config.py` 新增 `trace_log_path`（默认 `service/data/traces.jsonl`，空串自动回退默认值）；`main.py` lifespan 已切换为 `JsonlTraceStore`；测试基座隔离至 `tmp_path`。 | 已完成 |
| **P1-1** | 受控 MCP Client 桥接 | 零依赖新增 `agent/mcp_client.py`（`HttpMcpTransport` 支持 JSON/SSE，`StdioMcpTransport` 支持本地子进程，`McpToolAdapter` / `McpToolRegistry`）；默认强制 `READ`、仅显式 `write_tools` 标 `WRITE` 并走审计；`config.py` 新增 `mcp_servers_json`；`main.py` 挂载至 `ControlledToolAgent` 并暴露脱敏只读接口 `GET /api/mcp/tools`。 | 已完成 |
| **P1-2** | 多模态 `MessageChain` 与 VLM 视觉理解 | `core/channel.py` 新增 `MessageSegment` / `MessageChain`（支持 `split_text_chunks`）；`agent/llm.py` 支持多模态 `ChatTurn` 与 OpenAI Vision `content` 块；`ControlledToolAgent` / `LLMClientToolModel` / `SingleTurnAgentRunner` 透传 `image_urls`；`config.py` 新增默认关闭灰度开关 `vision_understanding_enabled` 与 `humanlike_split_reply_enabled`；`pipeline.py` 支持视觉咨询分流（定制关键词/非图片附件仍走定制链路）及拟人分段发送。 | 已完成 |
| **P1-3** | 按 UMO 绑定 Persona 与长对话摘要压缩 | 新增 `agent/persona.py`（`PersonaRegistry` 最长前缀路由、自定义覆盖同长度默认人设、叠加于 `reply-rules.md` 底座之上）；`session/models.py` 新增 `BuyerSession.summary` 与 `compress_messages_to_summary()`（溢出滑窗自动脱敏压缩并持久化）；`config.py` 新增 `agent_personas_json`；`main.py` 注入全部运行器并暴露只读接口 `GET /api/personas`。 | 已完成 |
| **P1-4** | 轻量混合检索知识库（RAG） | 零依赖新增 `agent/rag.py`（中文 unigram/bigram `tokenize_zh`、Okapi `BM25Index`、可选 OpenAI 兼容 `HttpEmbeddingClient` 与 `HybridRetriever` RRF 融合；Embedding 故障静默降级纯 BM25）；升级 `builtin_tools.py` 的 `search_reply_rules` 与 `get_item_knowledge`（支持 `query` 模糊检索并保持精确 `item_id` 兼容）；`config.py` 新增可选 `embedding_*` 配置。 | 已完成 |
| **P1-5** | 多模型按能力路由角色池（P1 收口） | 扩展 `agent/providers.py`：`ProviderSpec`/`ProviderStatus` 新增 `roles` 字段，`ProviderRegistry.for_role()` 返回共享锁与 failover 审计的 `RoleRoutedLLMClient`（支持 `chat_fast`、`chat_agent`、`vision` 等角色路由与通用项兜底）；`pipeline.py` 与 `main.py` 接线多角色路由并在 `/api/llm/providers` 暴露 `roles`。 | 已完成 |
| **P2-1** | 轻量插件 Hook 与通用 UMO 定时任务引擎 | 新增 `core/plugins.py`（`PluginRegistry` 支持 `before_event`/`after_reply`、热启停与异常隔离；`after_reply` 后仍强制过 `guard_check`）并接入 `UnifiedPipeline`；新增 `core/scheduler.py`（`UmoScheduler` 支持防重入、热启停与 `send_by_umo` 主动推送）；`main.py` 暴露 `/api/plugins`、`/api/plugins/{id}/toggle`、`/api/scheduler/jobs`、`/api/scheduler/jobs/{id}/toggle`。 | 已完成 |
| **P2-2** | 桌面端 AstrBot 扩展控制面对接 | 同步 `shared/api.ts` 与 `api/adapters.ts`（MCP 工具池、Persona、插件、定时任务与 `ProviderStatusView.roles`）；新增 `AgentExtensionsPanel.tsx`（接入设置页「通用接入」Tab，支持 MCP/Persona 只读展示及插件/定时任务热启停）；LLM 列表同步展示能力角色标签。 | 已完成 |

## 3. 待验证 / 遗留事项

- `service/wechat_pc/` 本机微信 4.x 真机收发、OCR/UIA 稳定性与风控策略验证。
- `pyxianyu` 真实账号字段校准（工作区当前存在相关未提交改动，待验证）。
- 桌面端安装包在真实后端与多渠道环境下的端到端回归。
- 个人微信媒体消息入站支持。

## 2026-12-31 · 商品获取与信息同步

- 已迁移参考项目 e9243f7 的在售商品批量拉取、详情映射、历史会话回填、运行中凭据刷新与退避重连。
- 登录/启动后台同步；登录页展示分项进度和重试，商品/会话页提供手动入口；重复回填去重且不触发回复，商品手工补充资料与编辑草稿保留。
- 本地学习档案按消息时间合并，当前买家上下文可以回读既有档案；补充旧会话时间格式兼容和停止任务不再落盘的回归测试。
- 离线验证覆盖换号消费者重建、历史禁发、暂停状态、分页/部分失败、超时重试、商品映射与界面调用；真实账号收发、平台字段及同步完整性仍需本机验收。未新增依赖或构建安装包。

## 2026-12-31 · 历史消息同步上限调整

每个会话的历史同步上限由 20 条调为 60 条，会话数量仍为最近 20 个；会话本地缓存由 50 条对齐为 60 条，避免回填后截断。
