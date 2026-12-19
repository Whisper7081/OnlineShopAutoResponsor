# PROCESS.md — 2.0 开发进度

本文件集中记录 `2.0/`（当前开发版本）的开发进度（已实现 / 未实现 / 待验证），从 `2.0/` 的 `README.md`、`README.en.md`、`AGENTS.md` 中拆分而来，并已按 `2.0/` 实际源码核对校准。开发与安全规则见 [`AGENTS.md`](AGENTS.md)，项目入口与运行方式见 [`README.md`](README.md)，交付记录见 [`../日志.md`](../日志.md)。

## 已实现能力

- **闲鱼处理链路**：闲鱼消息自动回复、回复护栏与人工暂停/恢复。
- **QQ 官方 Bot**：群消息接入、`pause` / `resume` / `status` / `reply` / `note` / `copysend` / `help` 指令、通知和可选群答疑。
- **企业微信后端（`service/wecom/`）**：
  - 官方智能机器人 API 模式 WebSocket 长连接、目标内部群 `@` 消息进入共享 `core` 指令派发器（`gateway.py`、`worker.py`、`runtime.py`）。
  - 群机器人 webhook 与智能机器人主动推送通知，可通过 `WECOM_NOTIFY_TRANSPORT` 选择 webhook、智能机器人主动推送或自动选择（`notify.py`）。
  - URL 回调模式加解密与验签（`crypto.py`、`runtime.py`、`tests/test_wecom_callback.py`）。
  - 群机器人图片通知、智能机器人图片发送及入站图文混排 `image` 附件解析（`media.py`、`notify.py`、`client.py`、`events.py`、`tests/test_wecom_media.py`）。
  - `GET /api/wecom/status` 状态接口、`service/scripts/wecom_check.py` 自检脚本及离线测试（`tests/test_wecom_*.py`）。
- **共享多渠道防冲突（`service/core/`）**：跨渠道会话互斥锁与 `takeover` / `接管` 指令——当某一渠道（如 QQ 或企业微信）正在回复/接管某买家时，自动拦截其他渠道的 `reply` / `note` / `copysend` / `pause` 操作并记录 `*.channel.conflict` 审计，同时通过进程内按买家锁避免并发抢答；`status` 显示当前接管渠道，`resume` 自动释放渠道锁。
- **Electron 桌面端（`desktop/`）**：
  - 登录态、会话、告警、系统设置、商品资料和学习档案等页面；多供应商 LLM 支持独立 API Key 注入。
  - 设置页已提供「企业微信 Bot 配置」Tab（`WecomSettingsForm.tsx`、`SettingsPage.tsx`），涵盖长连接 / webhook / URL 回调配置；敏感凭据经 `safeStorage` 加密保存、留空保留并注入 `WECOM_*` 环境变量（`configStore.ts`、`configStore.test.ts`、`SettingsPage.test.tsx`）。
- **本地学习与监控**：每日总结、话术沉淀、客户档案、高频问题与告警。

## 未实现 / 待验证事项

- 企业微信真实内部群联调仍待完成。
- 群内图片 `copysend`：共享指令派发逻辑（`service/core/commands.py`、`dispatcher.py`）与入站 `image` 附件解析（`service/wecom/events.py`）已就绪，但受平台群聊入站限制，尚待真实群验证。
- 微信 1 对 1 通道（P3）尚未实现。
- 个人微信 / 个人微信群没有官方 Bot 接入方案，需要自己开发

## 平台能力边界

- 企业微信只支持企业内部群；群聊只接收文本/图文混排，外部群不支持。
- 个人微信、个人微信群无官方 Bot API，不接入。

## 核对说明

原英文 `2.0/README.en.md` 与根目录 `README*.md` 曾停留在早期 P1 描述（写为“URL 回调、媒体发送、桌面端企微设置页尚未实现”）。经核对 `2.0/` 实际源码与测试文件后确认：`crypto.py`、`media.py`、`WecomSettingsForm.tsx` 及对应测试均已落地，因此本文件已校准为当前真实状态。

## 关联文档

- [企业微信接入技术调研](docs/wecom-integration-design.md)：平台能力边界、协议与限制
- [企业微信实施任务清单](docs/wecom-implementation-plan.md)：已完成与待办事项
- [开发计划](docs/development-plan.md)：项目进度快照与后续事项
- [全仓库开发进度总览](../PROCESS.md) · [1.0 开发进度](../1.0/PROCESS.md) · [统一交付日志](../日志.md)
