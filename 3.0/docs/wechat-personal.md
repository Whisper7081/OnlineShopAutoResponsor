# 个人微信号 / 个人微信群接入说明

3.0 按维护者 2026-12-19 授权接入个人微信号和个人微信群。当前阶段实现**后端到个人微信的捞人 / 定制订单 / 告警通知**、**个人微信群/联系人入站指令到共享指令派发器**（pause / resume / status / reply / note / copysend / help），以及**桌面端个人微信配置、状态与受限扫码入口**。

## 组成

```text
FastAPI 后端 (service/wechat/)
    │ 本机 HTTP：/send、/status
    ▼
Wechaty 桥接进程 (3.0/wechat-bridge/)
    │ 个人微信号登录态、二维码、群/联系人查找
    ▼
个人微信群（room） / 个人联系人（contact）
```

- `service/wechat/targets.py`：解析 `WECHAT_NOTIFY_TARGETS`，支持 `room:`、`contact:` 与 `group:` 别名。
- `service/wechat/bridge.py`：桥接 HTTP 客户端；最多重试 3 次，同一请求使用稳定 `request_id`，4xx 不重试。
- `service/wechat/notify.py`：实现 `core.notify.Notifier` 的捞人 / 定制 / 告警通知，审计摘要不含聊天正文和联系人标识。
- `service/wechat/runtime.py`：按配置装配桥接客户端、通知器和共享 `CommandDispatcher`（`WECHAT_PROFILE`）；全空关闭，半配置启动失败。
- `service/wechat/ingest.py`：校验入站会话是否属于 `WECHAT_NOTIFY_TARGETS`，再交给共享指令派发器。
- `wechat-bridge/bridge.mjs`：独立 Wechaty 进程，固定监听 `127.0.0.1`；提供 `/status`、`/login`、`/login/qr`、`/send`。

## 启动桥接

在 `3.0/wechat-bridge/` 执行：

```powershell
npm install
$env:WECHAT_BRIDGE_TOKEN = "与后端一致的随机口令"
$env:WECHAT_BRIDGE_PORT = "8787"
npm start
```

浏览器打开 <http://127.0.0.1:8787/login>，用手机微信扫码并在手机上确认登录。二维码只在桥接进程内存和本机页面显示，不写入日志、审计或仓库。

桥接环境变量：

| 变量 | 默认值 | 说明 |
|---|---|---|
| `WECHAT_BRIDGE_PORT` | `8787` | 仅监听 `127.0.0.1` 的 HTTP 端口 |
| `WECHAT_BRIDGE_TOKEN` | 空 | `/send` 的 Bearer 口令；建议设置随机值并与后端一致 |
| `WECHAT_BACKEND_URL` | 空 | FastAPI 地址（如 `http://127.0.0.1:10086`）；配置后桥接会把入站文本消息转发到 `/api/wechat/events` |
| `WECHATY_NAME` | `xianyu-personal-wechat` | Wechaty 本地登录态名称；登录态文件不得提交 |
| `WECHATY_PUPPET` | `wechaty-puppet-wechat4u` | 默认无需 Chromium 的 Wechaty 个人微信 puppet，可按需要替换 |

## 后端配置

后端只从环境变量读取配置（不要修改 `.env`）：

| 变量 | 示例 | 说明 |
|---|---|---|
| `WECHAT_BRIDGE_URL` | `http://127.0.0.1:8787` | 桥接地址；留空表示关闭个人微信通知 |
| `WECHAT_BRIDGE_TOKEN` | 随机口令 | 必须与桥接进程一致 |
| `WECHAT_NOTIFY_TARGETS` | `room:运营群,contact:老板` | 至少一个目标；可填群名/ID、联系人昵称/别名/ID |
| `WECHAT_NOTIFY_TEXT_LIMIT` | `2000` | 通知文本截断上限 |
| `WECHAT_BRIDGE_TIMEOUT_SECONDS` | `10` | 单次桥接请求超时 |
| `WECHAT_BRIDGE_MAX_ATTEMPTS` | `3` | 发送重试上限（代码钳制 1–3） |
| `WECHAT_ADMIN_USER_IDS` | 空 | 允许在个人微信群/联系人会话执行指令的微信 sender ID，逗号分隔；留空且未开启全员时所有指令拒绝 |
| `WECHAT_ALLOW_ALL_MEMBERS` | `false` | 是否允许目标会话内任意成员执行指令（仅建议测试群） |

启动 FastAPI 后：

```powershell
Invoke-RestMethod http://127.0.0.1:10086/healthz | Select-Object wechat_configured
Invoke-RestMethod http://127.0.0.1:10086/api/wechat/status
```

`/api/wechat/status` 返回 `configured`、`notify_target_count`、`logged_in`、`ready`、`last_error`、`commands_ready`、`admin_count`；不返回 token、二维码或联系人标识。

`WECHAT_NOTIFY_TARGETS` 同时作为允许执行入站指令的会话白名单。后端只接受配置目标（按群名/ID、联系人昵称/别名/ID 匹配）的消息；`WECHAT_ADMIN_USER_IDS` 默认空时拒绝所有指令，可在测试群设置 `WECHAT_ALLOW_ALL_MEMBERS=true` 临时放开。

## 桌面端配置与扫码登录

1. 先按上一节单独启动 `wechat-bridge/`（桌面端当前不负责启动它），并让桥接进程的 `WECHAT_BRIDGE_TOKEN` 与桌面端保存的口令一致；桥接进程还应配置 `WECHAT_BACKEND_URL` 指向本地 FastAPI 地址，才能接收入站指令。
2. 打开桌面端「系统设置 → 个人微信配置」，填写桥接地址（如 `http://127.0.0.1:8787`）、桥接口令、通知目标（如 `room:运营群,contact:老板`）和指令管理员 sender ID；如需测试群全员执行指令，勾选允许全员并先在测试群验证。点击「保存并重启后端」后生效。
3. 点击「打开扫码登录页」。主进程在校验设置会话 token 后，只接受不含凭据、查询参数或片段的 HTTP(S) 本机 loopback 地址，并在系统浏览器打开其 `/login` 页面；二维码由桥接进程的本机页面显示，不经过 Electron 渲染进程、IPC 返回值或仓库/审计。
4. 用手机微信扫码并确认登录，然后回桌面页点击「刷新桥接状态」，确认“登录 已登录”和“发送就绪 是”。状态接口只返回登录/就绪、目标数量、管理员数量与脱敏错误码。

桌面端只把 `WECHAT_BRIDGE_URL`、通知长度、超时、重试次数和全员开关写入普通配置。`WECHAT_BRIDGE_TOKEN`、`WECHAT_NOTIFY_TARGETS` 与 `WECHAT_ADMIN_USER_IDS` 含凭据或联系人标识，仅经 Electron `safeStorage` 加密保存并作为环境变量注入后端；页面只显示是否已配置及后端返回的数量，留空保存不会覆盖旧值。

后端不会在桌面端保存桥接进程的二维码或登录态。若修改桥接口令，必须同时更新桥接进程环境变量后再重新登录。

## 登录后的真实发送自检

在 `3.0/service/` 目录执行（使用桌面版时，对应配置在桌面端安全存储中，CLI 只适用于已导出/以环境变量启动的独立后端）：

```powershell
python scripts/wechat_check.py --wait-login 120
python scripts/wechat_check.py --send "个人微信桥接自检"
```

`--wait-login` 最多等待 300 秒直到扫码登录且 `ready`；`--send` 会向全部已配置通知目标发送同一段文本，并写入后端审计。脚本只输出目标数量与成功/失败结果，不输出口令、二维码、群名或联系人标识。执行前确认已处于测试账号/测试群范围；真实平台的登录与发送结果仍以维护者本机联调为准。

## 桥接协议

- `GET /status`：`{ok, logged_in, ready, error, qr_available}`。
- `GET /login`：本机扫码登录页面。
- `GET /login/qr`：登录二维码 data URL（仅本机，不落日志）。
- `POST /send`：需要 `Authorization: Bearer <WECHAT_BRIDGE_TOKEN>`；请求体为 `{target_kind, target, text, request_id}`。成功返回 `{ok:true, request_id, deduplicated}`；未登录 503、目标不存在 404、发送失败 502、参数错误 400。
- `POST /api/wechat/events`（桥接调用后端）：携带 `Authorization: Bearer <WECHAT_BRIDGE_TOKEN>` 和 `{event_id, conversation_kind, conversation_id, conversation_name, conversation_alias, sender_id, text, mentioned_self, msg_type}`；返回 `{ok, handled, reason, reply}`，桥接把 `reply` 发回原个人微信群或联系人。

桥接成功发送按 `request_id` 在内存中缓存 10 分钟，避免后端超时重试导致重复发送；桥接重启后缓存清空。

## 当前能力与边界

- 已实现：后端触发捞人 / 定制订单 / 告警后，向配置的个人微信群和个人联系人发送通知；失败只写审计，不打断给闲鱼买家的兜底回复。
- 已实现：独立桥接进程的扫码登录页面、登录态状态接口、群/联系人解析与成功幂等缓存；个人微信文本消息转发到 `/api/wechat/events`，共享指令派发器执行 `pause` / `resume` / `status` / `reply` / `note` / `copysend` / `help`，回复发回原会话。
- 已实现：桌面端个人微信配置/状态页、加密保存口令/通知目标/管理员标识、受限本机扫码入口，以及 `wechat_check.py` 登录后自检脚本。
- 尚未实现：图片/文件/语音入站；真实个人微信号扫码登录、测试群指令代发与真实闲鱼发送仍需本机联调。
- `wechaty-puppet-wechat4u` 是社区个人微信 web 协议实现，平台升级可能导致登录或收发失效；真实账号测试前不要把它当作稳定生产能力。
- 桥接依赖 `wechaty`、`wechaty-puppet-wechat4u`、`qrcode`，仅在 `3.0/wechat-bridge/package.json` 中声明；不要混用 1.0/2.0 的依赖。
