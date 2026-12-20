# 个人微信接入：从网页版协议切换到电脑客户端（设计与选型）

> 状态：P1–P5 已完成（2026-12-20）。`wechatauto-replica` 1.3.0.12 已装入项目 venv；
> 网页版桥接、`wechaty*` 依赖、桌面端桥接/扫码 IPC 与 UI 已删除；PC 入站轮询已接。真机未验证。
> 风控口径见 [`wechat-pc-risk-control.md`](wechat-pc-risk-control.md)。
> 结论先行：**网页版协议（`wechaty-puppet-wechat4u`）退役**；改为「本机微信 4.x 客户端」接入，
> 读取走本地数据库解密，发送走 UIA + 坐标/OCR 混合驱动，**不做 DLL 注入**。
> 第三方依赖 `wechatauto-replica` 已获维护者授权并安装（可选依赖组 `wechat-pc`）。

## 1. 背景

**通道边界（先划清）**：个人微信只承载「运营群通知 + 群内指令回执」，联系人就是维护者自己的群/人；
**买家对话在闲鱼**，由 `service/xianyu/` 处理，不经过个人微信，也不在 `WECHAT_NOTIFY_TARGETS` 里。
本方案的所有节奏、白名单、风控参数都只作用于运营群消息，与买家无关。

现行方案是独立 Node 进程 `3.0/wechat-bridge/`，用 Wechaty + `wechaty-puppet-wechat4u` 走**微信网页版协议**。
该协议已被腾讯长期收紧：

- Wechaty 官方文档：2017 年之后注册的微信号**可能无法登录网页版**，UOS 补丁自 2022-01-01 起失效
  （[Puppet Provider: WeChat](https://wechaty.js.org/docs/puppet-providers/wechat)）。
- 2025–2026 年社区反馈普遍是「扫码后提示该账号不支持网页版」，即使登上也会被踢。

即：网页版桥接的登录成功率取决于账号白名单，不能作为产品能力。维护者要求直接接**电脑客户端**。

## 2. 本机环境事实（2026-12-20 实测）

| 项 | 值 |
|---|---|
| 客户端 | `C:\Program Files\Tencent\Weixin\Weixin.exe`，`FileVersion=4.2.1.11` |
| 注册表 | `微信 4.2.1.11`，安装目录 `C:\Program Files\Tencent\Weixin` |
| 其他 | 企业微信 `5.0.16.6016`（与本方案无关） |

即目标平台是 **微信 4.x（Weixin.exe）**，不是 3.9.x（WeChat.exe）。这直接排除了一批只适配 3.9 的 hook 方案。

## 3. 候选方案矩阵

| 方案 | 代表项目 | 适配 4.2.1.11 | 收 | 发 | 侵入性 | 主要风险 | 结论 |
|---|---|---|---|---|---|---|---|
| 网页版协议 | `wechaty-puppet-wechat4u`（现行） | 登录受限 | ✅ | ✅ | 无（协议） | 账号可能根本登不上 | **退役** |
| 3.9 注入 hook | [WeChatFerry](https://github.com/lich0821/WeChatFerry) `wcferry` 39.5.2 | ❌ 仅 3.9.12.51 | ✅ | ✅ | DLL 注入 | 需降级到 3.9 并伪装版本，老客户端可能被服务端拒绝；封号风险 | 不选 |
| 4.x 注入 hook | [aixed/WeChat-Hook](https://github.com/aixed/WeChat-Hook)（4.1.10.27）、[wx-basic-bridge](https://github.com/ssq123123/wx-basic-bridge)（4.1.9.23）、[WPpython](https://github.com/HdShare/WPython)（≤4.1.13.48） | ❌ 均未覆盖 4.2.1.11 | ✅ | ✅ | DLL 注入 | 偏移与版本死绑，微信每次升级即失效；注入行为本身违反协议、易被风控 | 不选（备选） |
| 纯 UIA 自动化 | `wxauto` | ❌ 4.x 自绘渲染后控件树为空 | ✅ | ✅ | 低 | 4.x 起基本不可用 | 不选 |
| **DB 解密 + UIA/OCR 混合** | [wechatauto-replica](https://github.com/fanyuantaier/wechatauto-replica) 1.3.0.12 | ✅ 真机验证 4.2.1.11 | ✅ 轮询解密库 | ✅ UIA 优先、坐标+OCR 兜底 | 极低（无注入，仅只读内存取密钥 + 写 1 字节无障碍开关） | 发送依赖窗口可见/解锁；OCR 需中文语言包；第三方维护风险 | **选它** |
| 本地库只读 | chatlog 类工具 | ✅ | ✅ | ❌ | 低 | 只能读，不能回 | 仅作降级 |

### 3.1 为什么选「DB 解密 + UIA/OCR」

- 版本匹配：`wechatauto-replica` 的 v1.3.0.3 专门修了 **4.2.1.11 的 cfg 主密钥提取**（真机 24/24 库密钥派生成功），
  v1.3.0.12 又在 4.2.1.11 上把入站延迟从 ~11.9s 降到 ~1.5s（WAL 快路径）。这是目前唯一对**这台机器上的版本**
  有真机验证记录的方案。
- 不做注入：读 = 解密本机 SQLCipher 4 文件（只读内存取 32 字节密钥）；写 = UIA + `SendInput` + 剪贴板 + OCR；
  唯一的跨进程写是 1 字节无障碍开关。相对 DLL 注入，风控暴露面和崩溃风险都低一个量级。
- 能力够用：文本收发、群聊、@、文件/图片、语音、历史导出都有；入站是 1s 轮询（新消息 ~1.5s 可见）。

### 3.2 已知代价（必须接受）

1. **发送是 GUI 操作**：需要桌面解锁、微信窗口可响应；锁屏时发送明确失败。
2. **发送慢**：单条约 10s 级（开窗 + 定位 + 粘贴 + 回读校验），不适合高频群发。
3. **版本漂移**：DB 读取对版本不敏感；发送的布局常量随小版本变化，可能需要校准。
4. **第三方维护风险**：作者是高一学生，自述更新频率低；仓库随时可能消失。引入时必须锁定版本并留本地副本。
5. **合规**：第三方自动化违反微信用户协议，账号可能被风控/限制/封禁。仅限本人已登录账号、测试号先行。

## 4. 目标架构

保留现有 HTTP 契约不变，替换传输层实现：

```text
桌面端 (Electron)
   │  只调 FastAPI，不再托管子进程/扫码页
   ▼
FastAPI 后端 (service/)
   │  WECHAT_TRANSPORT=pc
   ▼
service/wechat_pc/            ← 新增，进程内适配器
   ├─ driver.py   对 wechatauto 的最小封装（lazy import）
   ├─ inbound.py  Listener 轮询 → ChannelEvent → CommandDispatcher
   └─ outbound.py 白名单校验 → 发送 + DB 回读校验
   ▼
本机微信 4.x 客户端（已登录）
```

- `service/wechat/`（现有）继续负责：目标解析、白名单、通知格式、审计、运行时装配；
  只把「怎么把消息送到微信」从 `WechatBridge`（HTTP→Node）换成 `PcWechatClient`。
- `wechat-bridge/`（Node/Wechaty）已删除。
- 进程内而不是独立进程：发送/读取都要求与微信同一 Windows 会话，独立进程反而多一层部署负担；
  同时避免桌面端打包 Python 运行时。

### 4.1 传输选择

网页版桥接删除后只剩 PC 适配器：`WECHAT_TRANSPORT`、`WECHAT_BRIDGE_URL`、`WECHAT_BRIDGE_TOKEN`
均已移除。`WECHAT_NOTIFY_TARGETS`、`WECHAT_ADMIN_USER_IDS`、`WECHAT_ALLOW_ALL_MEMBERS` 语义不变。

### 4.2 入站映射

| 桥接概念 | PC 适配器取值 |
|---|---|
| `event_id` | `local_id + shard + sort_seq` 组合指纹（DB 无全局唯一 id） |
| `conversation_kind` | `room` / `contact` |
| `conversation_id` | 群 `username` / 联系人 `username`（wxid） |
| `conversation_name` | 群名 / 备注或昵称 |
| `sender_id` | 发送者 `username`（群内按分片 `Name2Id` 解析，库已修） |
| `text` | 文本正文；非文本按类型标记，媒体暂不入站 |
| `mentioned_self` | 文本中以 `@<本机昵称>` 开头判定（与现桥接一致） |

去重：适配器维护 `(conversation, local_id, shard)` 水位，重启后从 `sort_seq` 水位续读；派发器自身的
`event_id` 去重继续生效。

### 4.3 出站

`send(target, text, request_id)` → 白名单二次校验 → `quick_send(text, who, verify=True)` →
失败返回结构化错误（`not_logged_in` / `window_unavailable` / `verify_failed`），不重试、不自动切号。

图片走同一套闸门：

- `send_image(target, path)` → 白名单 → 风控/节奏 → `quick_send_image(path, who, verify=True)`；
- `save_image(target, local_id, save_dir)` → 白名单 → `MediaDownloader.download_image(..., tier="best")`，
  返回落盘路径；只读，不计入发送频率。

媒体**入站**（群成员发来的图片进入派发器/学习流水）仍未接，属于 P3 之后的工作。

## 5. 分阶段实施

| 阶段 | 内容 | 验证 |
|---|---|---|
| P0（本轮） | 本文档；网页版标记 deprecated；确认依赖与风险 | 文档评审 |
| P1 | `service/wechat_pc/` 骨架 + fake driver + 单测；`WECHAT_TRANSPORT` 开关 | 离线测试全绿，不影响现有功能 |
| P2 | 只读接入：Listener → 入站指令（先只 `status`/`help`） | 真机：群内发 `/status` 有回复 |
| P3 | 写操作：`pause`/`resume`/`reply`/`note`/`copysend` + 审计 | 真机：`/reply` 能代发且 DB 回读通过 |
| P4 | 桌面端：去掉「启动桥接/扫码登录」，改「检测本机客户端」状态卡 | 桌面测试 + 手测 |
| P5 | 删除 `wechat-bridge/`、`wechaty*` 依赖、相关 IPC | 全量回归 |

每阶段独立可回退：`WECHAT_TRANSPORT=bridge` 仍是逃生门，直到 P5。

## 6. 验证清单（真机）

1. `wechatauto doctor`：账号 / 数据库密钥 / 图片密钥 / 控件树四项状态。
2. 只读：`wechatauto listen <测试群>` 能收到新消息。
3. 发送：`wechatauto send "自检" --to <测试群> --verify` 成功且回读一致。
4. 后端：`WECHAT_TRANSPORT=pc` 启动后 `/api/wechat/status` 显示 `pc / logged_in=true`。
5. 入站：测试群发 `/status buyer-x`，审计出现 `wechat.command`，actor 为 `wechat:<sender>`。
6. 出站：`/reply` 后买家侧收到，`wechat.reply` 审计 `verify=ok`。
7. 负向：锁屏/退出微信时发送返回明确失败，不重试、不误报成功。

## 7. 需要维护者确认的事项

1. **新增依赖**：已于 2026-12-20 获授权并安装到项目 venv（`wechatauto-replica` 1.3.0.12，
   带入 `uiautomation`/`pywin32`/`pillow`/`opencv`/`winrt-ocr` 等 25 个包，未升级或删除任何既有依赖；
   可选依赖组为 `wechat-pc`）。
2. **风险接受**：第三方自动化违反微信协议，存在账号被限制/封禁的可能；建议先用测试号跑 P2–P3。
3. **运行形态**：后端需运行在已登录微信的同一 Windows 会话（不能是 Session 0 服务）。
4. **锁屏策略**：发送要求解锁桌面；是否需要「锁屏时只读不写」的降级开关。

## 8. 备选与退出条件

- 若 P2/P3 在真机上失败（密钥取不到 / 控件树激活不了 / 发送定位漂移），退回
  「DB 只读 + 人工回复」半自动模式，不做发送。
- 若坚持要 4.x 注入方案，需自行维护版本偏移表，风险与工作量都高于本方案，不作为默认路径。
