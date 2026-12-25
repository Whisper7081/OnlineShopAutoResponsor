# PROCESS.md — 全仓库开发进度总览

本文件集中记录全仓库各版本的开发进度与当前演进方向。当前唯一活跃开发工作区是 `3.0/`；`2.0/` 与 `1.0/` 只读保留。协作规则见 [`AGENTS.md`](AGENTS.md)，交付记录见 [`日志.md`](日志.md)。

## 版本状态总表

| 版本 | 状态 | 概要 |
|---|---|---|
| [`3.0/`](3.0/PROCESS.md) | **当前开发版本** | 闲鱼自动回复、QQ/企微/个微（本机 4.x 方向）适配、Electron UI 重构与安装包构建已完成；正在推进 AstrBot 风格 Agent 驱动架构文档与分阶段改造。 |
| [`2.0/`](2.0/PROCESS.md) | 只读基线 | 保留既有闲鱼、QQ、企业微信、桌面端与学习监控实现，禁止修改。 |
| [`1.0/`](1.0/PROCESS.md) | 历史归档 | 历史完整源码快照，禁止修改。 |

## 3.0 当前状态速览

### 已实现（详见 [3.0/PROCESS.md](3.0/PROCESS.md)）
- **核心客服链路**：闲鱼 `mock` / `pyxianyu` 适配、会话状态机（`auto / paused / closed`）、`reply-rules.md` 规则底座、输出护栏 `guard.py`、滑窗限流、幂等去重与审计日志。
- **多渠道适配与防冲突**：QQ 官方 Bot（WS/Webhook）、企业微信（智能机器人 WS / 群机器人 Webhook / 回调加解密）、个人微信通知与指令适配层（`service/wechat/`），共享 `core/dispatcher.py` 与跨渠道接管互斥锁（`takeover`）。
- **个人微信 4.x 方向**：网页版 Wechaty 桥接已退役删除，切换为 `service/wechat_pc/`（读取本地库 + UIA/OCR 发送），已完成适配器骨架与风控/节流模块；**真实账号与真机验证待完成**。
- **桌面端与打包**：统一设计令牌、`components/ui/` 基础组件、应用外壳与 8 个业务页面重做，敏感凭据经 `safeStorage` 托管；已完成后端与 Windows 安装包构建。
- **旁路汇报与监控**：`ReplyReporter` 默认 60s 窗口合并汇报至 QQ 群；`learning/` 话术/买家档案与 `monitor/` 告警聚合。

### 规划中：AstrBot 风格 Agent 驱动架构（3 阶段）
基于现有 `core/channel.py` 与 `agent/` 骨架，补齐 4 个最小模块（详细规格见 [3.0/TECH.md](3.0/TECH.md)）：

1. **阶段 1（后端最小闭环）**：在 `core/` 补 `umo`、`AdapterManager`、`Pipeline`、`AgentTool` 协议；在 `agent/` 落地受控 Tool-Calling 循环（白名单工具 + 步数上限），用 `mock` 通道跑通离线测试。
2. **阶段 2（多平台收拢）**：将 `xianyu` / `qq` / `wecom` / `wechat` 挂入 `AdapterManager`，按 `umo` 统一路由入站与出站。
3. **阶段 3（桌面端对接）**：按 FastAPI `/docs` 更新共享类型，新增 Schema 驱动通用接入配置页与会话内 Agent 运行轨迹面板。

### 待验证 / 遗留
- `service/wechat_pc/` 本机微信 4.x 真机收发与风控策略验证。
- `pyxianyu` 真实账号字段校准与长期稳定性观察（当前工作区存在相关未提交调整）。
- 桌面端安装包连接真实后端与各渠道的端到端回归。

## 关联文档

- [3.0 开发进度明细](3.0/PROCESS.md) · [3.0 领域知识](3.0/KNOWLEDGE.md) · [3.0 技术架构](3.0/TECH.md) · [3.0 STEP](3.0/STEP.MD)
- [2.0 开发进度（只读）](2.0/PROCESS.md) · [1.0 开发进度（只读）](1.0/PROCESS.md)
- [统一交付日志](日志.md)
