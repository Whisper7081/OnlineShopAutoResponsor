# AGENTS.md — 4.0 协作规则

`4.0/` 是基于 `3.0/` 复制建立的新开发工作区：**已彻底移除个人微信相关能力（`wechat` / `wechat_pc`），仅保留闲鱼（Xianyu）、QQ 官方 Bot（`qq`）与企业微信（`wecom`），架构保持不变**。

`1.0/` 与 `2.0/` 为只读历史快照；`3.0/` 保留为当前在用版本。请勿在 `4.0/` 任务中编辑、删除或混用 `1.0/`、`2.0/`、`3.0/` 的 `.env`、依赖目录或构建产物。完整总规则见根目录 [`../AGENTS.md`](../AGENTS.md)。

## 1. 凭据与安全红线

- 禁止将 Cookie、AppSecret、AppID、API Key、token、webhook URL、二维码或个人信息写入代码、日志、审计、提交内容或明文配置。
- 禁止修改 `.env`；后端只从环境变量读取配置，桌面端敏感字段仅走 Electron `safeStorage`。
- 渲染进程严禁访问文件系统、系统钥匙串、环境变量或 Node API；保持 `contextIsolation: true`、`nodeIntegration: false`。
- 不编造商品、订单、物流、销售额等业务数据。

## 2. 架构与接口约束

- **硬边界**：适配层（`service/xianyu/`、`service/qq/`、`service/wecom/`）**不得直接依赖 `service/agent/`**；跨层能力一律经 `service/core/` 协议与依赖注入衔接。
- **契约先行**：先实现并验证 FastAPI 后端接口（以 `/docs` 为准），再更新桌面端共享类型与调用方；禁止调用或伪造未实现接口。
- **渠道范围**：`4.0/` 仅维护 **闲鱼（`xianyu`）+ QQ 官方 Bot（`qq`）+ 企业微信（`wecom`）**，不再引入个人微信（`wechat` / `wechat_pc`）代码、配置、接口或界面。涉及闲鱼防站外引流护栏（拦截回复中的「加微信」「vx」等引导）属于业务安全规则，必须完整保留。
- **消息安全铁律**：
  - `agent/reply-rules.md` 始终作为 System Prompt 底座；
  - 会话处于 `paused` 时**绝不自动回复**；
  - 所有对外输出强制经过 `agent/guard.py:check_reply()`；
  - 所有写操作必须记录审计，并处理幂等、限流、超时和重试。
- **AstrBot 演进约束**（见 [`TECH.md`](TECH.md)）：
  - 受控 Tool-Calling Agent 必须限定白名单工具与最大步数上限；
  - 写入/协作工具必须写审计，`request_human_takeover(reason)` 必须触发通知并自动 `pause`；
  - 分阶段推进，不一把梭推翻现有链路。

## 3. 开发与交付流程

1. 修改前检查 `git status` 并阅读相关文档（[`KNOWLEDGE.md`](KNOWLEDGE.md)、[`TECH.md`](TECH.md)、[`PROCESS.md`](PROCESS.md)），保留他人已有改动。
2. 只运行与改动范围相关的检查（`ruff` / `mypy` / `pytest` 或 `pnpm lint` / `tsc` / `test`），并如实报告结果。
3. 每次交付向根目录 [`../日志.md`](../日志.md) 追加记录（日期、类型、实际使用模型、范围、改动、验证、遗留、提交状态）。
4. 未经维护者明确授权，不得新增/删除依赖，不得修改构建配置或执行 `git commit`、`push`、Issue/PR 操作。
