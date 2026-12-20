# 个人微信号 / 个人微信群接入说明

个人微信只承载**内部运营群通知 + 群内指令回执**；买家对话在闲鱼，不经过个人微信。

## 接入方式

网页版协议（Wechaty + `wechaty-puppet-wechat4u`）与 `3.0/wechat-bridge/` **已删除**。
现在唯一实现是 `service/wechat_pc/`：

- **读**：解密本机微信 4.x 的本地 SQLCipher 库，按会话水位轮询新消息；
- **写**：官方客户端 UI 自动化（UIA + 坐标/OCR），发送后用数据库回读校验；
- **不注入**、不改客户端、不多开；跨进程只写 1 字节无障碍开关。

依赖 `wechatauto-replica`（可选依赖组 `wechat-pc`），只装在 `service/.venv`。

## 组成

| 模块 | 职责 |
|---|---|
| `wechat_pc/driver.py` | 对 `wechatauto` 的最小封装；延迟导入，未安装返回 `pc_driver_missing` |
| `wechat_pc/client.py` | 发送/状态/图片能力，白名单硬校验 + 风控 + 拟人节奏 |
| `wechat_pc/guard.py` | 冷却、每分钟/每天熔断、去重、静默时段、失败熔断 |
| `wechat_pc/pacing.py` | 反应延迟、按字数模拟打字、偶发长停顿 |
| `wechat_pc/inbound.py` | 本地库轮询 → `WechatInboundEvent` → 共享指令派发器 |
| `wechat/notify.py` | 捞人 / 定制订单 / 告警通知（告警走 `urgent`，不排队） |
| `wechat/runtime.py` | 装配客户端、通知器、派发器与入站泵 |

## 配置

| 变量 | 示例 | 说明 |
|---|---|---|
| `WECHAT_NOTIFY_TARGETS` | `room:运营群,contact:老板` | 发送白名单 + 允许会话；至少一个，留空则关闭 |
| `WECHAT_ADMIN_USER_IDS` | `wxid_xxx` | 允许在群里执行指令的 sender ID |
| `WECHAT_ALLOW_ALL_MEMBERS` | `false` | 允许目标会话内所有人执行指令（仅测试群） |
| `WECHAT_NL_ENABLED` | `true` | 群里 @机器人 说人话，由 LLM 识别意图；只读 `status` 直接回答，写操作需确认 |
| `WECHAT_PC_*` | — | 发送风控、拟人节奏、入站轮询间隔；默认值见[风控说明](wechat-pc-risk-control.md) |
| `WECHAT_NOTIFY_TEXT_LIMIT` | `2000` | 通知文本截断上限 |

`WECHAT_BRIDGE_URL`、`WECHAT_BRIDGE_TOKEN`、`WECHAT_TRANSPORT` 已删除。

## 运行前提

1. 本机微信 4.x **已登录**，后端与微信处于同一 Windows 会话；
2. 发送要求桌面解锁；锁屏时只读不写，发送返回明确失败；
3. OCR 需要系统中文语言包；
4. 首次运行建议先跑 `python -m wechatauto doctor`，确认账号/库密钥/控件树四项。

## 桌面端

「系统设置 → 个人微信配置」只保留发送白名单、管理员、全员开关与通知长度。
不再有桥接地址、口令、启动桥接、扫码登录或退出登录；登录态由用户自己的微信客户端管理。

## 已知边界

- 媒体**入站**（群成员发来的图片/文件/语音进入指令链路）未实现；
- 出站图片已支持（`send_image`），保存图片需显式给出消息 `local_id`；
- 真实账号扫码/登录、发送定位、OCR 仍待真机验证；
- 风控口径与合规边界见 [`wechat-pc-risk-control.md`](wechat-pc-risk-control.md)。
