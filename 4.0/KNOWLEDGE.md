# KNOWLEDGE.md — 4.0 领域知识与业务规则

本文沉淀 `4.0/` 的核心业务概念、术语表、安全铁律与关键设计决策，供人和 Agent 快速建立准确上下文。技术实现细节见 [`TECH.md`](TECH.md)。

## 1. 业务定位

本项目面向**闲鱼店铺客服**场景，核心目标是：
1. 自动承接常见买家咨询，减少人工盯屏成本；
2. 遇到高风险、不确定或定制类问题时，**可靠拦截并及时“捞人”转人工**；
3. 支持运营在 QQ 群或企业微信群内用指令或自然语言接管买家会话，且多渠道之间**互斥防冲突**；
4. 所有写操作与自动化决策**可审计、可追溯、不编造**。

## 2. 核心术语表（Glossary）

| 术语 | 定义 | 所在位置 / 规划 |
|---|---|---|
| **UMO** | Unified Message Origin，统一消息寻址标识，格式 `<instance>:<target_type>:<id>`，如 `xianyu_shop1:buyer:<buyer_id>`、`wecom_default:chat:<chat_id>`、`qq_bot:group:<openid>`。 | `core/channel.py` |
| **ChannelEvent** | 通道无关的统一入站事件，携带 `channel`、`event_id`、`conversation_id`、`sender_id`、`text`、`attachments` 等。 | `service/core/channel.py` |
| **ChannelProfile** | 渠道画像，声明审计前缀、操作者前缀、暂停原因前缀、显示名与管理员环境变量名（已内置 `QQ_PROFILE`、`WECOM_PROFILE`）。 | `service/core/channel.py` |
| **AdapterManager** | 平台实例注册表，统一管理多平台实例的启停、健康状态、`config_schema` 及按 `umo` 主动出站。 | 规划新增于 `service/core/` |
| **Unified Pipeline** | 统一消息处理流水线：前置硬规则 → 指令优先 → Agent 运行器 → 后置硬护栏 → 发送/审计/轨迹。 | 规划收敛 `service/pipeline.py` |
| **AgentTool** | 供受控 Agent 调用的白名单工具，分为只读（查知识/上下文/规则）与写入协作（记笔记/抽订单草稿/转人工）。 | 规划新增协议于 `service/core/` |
| **AgentTrace** | 单次 Agent 推理的运行轨迹：命中规则、调用的工具链及耗时、是否被护栏拦截、转人工原因。 | 规划新增于 `service/core/` |
| **Guard（护栏）** | 所有对外回复发送前的强制安全校验（禁乱报价、禁交期承诺、禁站外引流等），不通过即降级人工接管。 | `service/agent/guard.py` |
| **Takeover（接管锁）** | 跨渠道（QQ / 企微）共享会话互斥锁，同一时刻仅允许一个接管渠道对同一买家发声；冲突写 `<channel>.channel.conflict` 审计。 | `service/core/dispatcher.py` |
| **ReplyReporter** | 旁路回复汇报器：默认按 60 秒窗口合并闲鱼自动回复与人工代发摘要，推送到 QQ 群；失败静默不影响主链路。 | `service/core/reply_report.py` |
| **Playbook** | 基于本地复盘与历史交互提炼的话术/经验库，不依赖云端猜测。 | `service/learning/` |

## 3. 业务与安全铁律

1. **回复规则为底座**：`4.0/agent/reply-rules.md` 永远作为 Agent 的 System Prompt 底座，包含固定定制话术（`## 定制订单话术`）。
2. **`paused` 绝不自动回复**：会话处于 `paused` 或 `closed` 时，严禁进入 Agent 自动回复链路；`paused` 仅记录入站消息。
3. **不编造事实**：商品详情缺失字段必须标明“未提供”，禁止猜测价格、库存、成色、交期或物流信息。
4. **先护栏再出站**：任何 LLM 输出都必须经过 `agent/guard.py:check_reply()`；模型异常、超时或超过最大工具步数一律降级为安全兜底话术并触发人工捞人。
5. **指令高于闲聊**：命中运营指令（`pause` / `resume` / `status` / `reply` / `note` / `copysend` / `takeover` / `help`）直接走 `CommandDispatcher`，不进入 LLM Agent 循环。
6. **白名单与最小权限**：
   - QQ / 企业微信仅允许配置的目标群与管理员白名单发送与接收；
   - Tool-Calling Agent 仅允许调用显式注册的白名单工具；
   - 写入/协作工具必须记录审计，且不包含敏感凭据或聊天隐私明文。

## 4. 关键历史决策记录（ADR 摘要）

### ADR-001：4.0 移除个人微信渠道，聚焦闲鱼 + QQ + 企业微信
- **背景**：个人微信依赖本机客户端与 UIA/OCR 驱动，维护成本与风控不确定性高。
- **决策**：在 `4.0/` 中彻底移除 `service/wechat/`、`service/wechat_pc/`、`GET /api/wechat/status`、`WECHAT_*` 配置与桌面端个人微信 UI/测试，仅保留 **闲鱼 + QQ 官方 Bot + 企业微信**。
- **注意**：闲鱼防站外引流护栏（拦截「加微信」「vx」等引导）属于业务安全规则，完整保留。

### ADR-002：适配层严禁直接依赖 `agent/`
- **背景**：多渠道并行演进时，若适配器直接 import Agent，会导致循环依赖、规则绕过与测试困难。
- **决策**：所有跨层能力（通知、意图、对话、买家上下文、工具）均在 `service/core/` 定义 `Protocol`，由 `service/main.py` 在运行期依赖注入组装。

### ADR-003：向 AstrBot 风格 Agent 驱动架构平滑演进
- **背景**：现有 `core/channel.py` 与 `agent/` 已具备约 60% 骨架，但各渠道事件、出站发送与 Agent 推理仍存在分散逻辑，且桌面端新增渠道需要硬写表单与 IPC。
- **决策**：不推翻重来，分 3 阶段最小化补齐 `UMO + AdapterManager`、`Unified Pipeline`、`Tool-Calling Agent` 与 `Config Schema + AgentTrace`，最大化复用现有模块与测试。

### ADR-004：密钥托管走 Electron `safeStorage`
- **背景**：桌面端面对多供应商 LLM 与多渠道凭据，严禁明文落盘或暴露给渲染层。
- **决策**：主进程用 Electron `safeStorage` 加密存储，通过子进程环境变量注入 FastAPI 后端；后端只读环境变量，渲染进程零密钥接触。

## 5. 常见踩坑与约定

- **多渠道重复回复**：务必通过共享接管锁与 `event_id` 幂等去重拦截，不要在单个适配器里私自缓存状态。
- **中文买家昵称含空格**：指令解析支持双引号包裹（如 `reply "小 明" 好的`），详见 `service/core/commands.py`。
- **旁路汇报不要阻塞主链路**：`ReplyReporter` 异常必须静默，不得影响买家回复主链路。
- **文档与代码一致**：发现旧文档与 `4.0/` 代码不一致时，以实际代码与 FastAPI `/docs` 为准，并及时更新 `PROCESS.md`、`TECH.md` 和根目录 `日志.md`。
