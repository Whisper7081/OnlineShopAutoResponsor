# 个人微信桥接进程

该目录是 3.0 的个人微信号 / 个人微信群外部桥接进程，使用 Wechaty 与
`wechaty-puppet-wechat4u`（无需 Chromium）。它只监听 `127.0.0.1`，由 FastAPI 后端通过
`WECHAT_BRIDGE_URL` 调用，也可由桌面端「个人微信配置 → 启动桥接/停止桥接」托管进程；
不把登录态、二维码或联系人标识写入仓库。

## 启动

开发或桌面端托管时，可在「个人微信配置」保存桥接地址（`http://127.0.0.1:<端口>`）、口令和
发送白名单后直接点击「启动桥接」。主进程会以 Electron 自带 Node 运行本脚本，把登录态写入
桌面 userData，不写入仓库；「停止桥接」只结束桌面端启动的该进程。

也可手动启动：

```powershell
cd 3.0/wechat-bridge
npm install
$env:WECHAT_BRIDGE_TOKEN = "与后端一致的随机口令"
npm start
```

浏览器打开 <http://127.0.0.1:8787/login>，用手机微信扫码确认登录。二维码只在
本机页面和进程内存中展示，不写入日志或仓库。

## 环境变量

| 变量 | 默认值 | 说明 |
|---|---|---|
| `WECHAT_BRIDGE_PORT` | `8787` | 固定监听 `127.0.0.1` 的端口 |
| `WECHAT_BRIDGE_TOKEN` | 空 | `/send`、`/logout` 的 Bearer 口令；建议与后端一致并随机生成 |
| `WECHAT_BACKEND_URL` | 空 | 后端地址（如 `http://127.0.0.1:10086`）；留空则不转发入站指令 |
| `WECHATY_NAME` | `xianyu-personal-wechat` | Wechaty 本地登录态文件名，保存在桥接运行目录之外时请用安全路径 |
| `WECHATY_PUPPET` | `wechaty-puppet-wechat4u` | 允许替换为其他 Wechaty puppet |

后端对应配置：

```powershell
$env:WECHAT_BRIDGE_URL = "http://127.0.0.1:8787"
$env:WECHAT_BRIDGE_TOKEN = "与桥接一致的随机口令"
$env:WECHAT_NOTIFY_TARGETS = "room:运营群,contact:老板"
```

目标可以填微信群的名称/ID 或联系人的昵称/别名/ID；建议先在测试群验证。
当前桥接支持后端通知发送（捞人 / 定制订单 / 告警），并在配置
`WECHAT_BACKEND_URL` 后把收到的文本消息转发到 `/api/wechat/events`，由后端按
`WECHAT_ADMIN_USER_IDS` 白名单执行共享指令并把回复发回原会话。后端通过
`GET /api/wechat/status` 查看桥接登录态、目标数量与指令就绪状态。

桥接 HTTP 协议新增 `POST /logout`（需 Bearer 口令）：清除登录态并重新进入扫码流程。
`WECHAT_NOTIFY_TARGETS` 同时是发送白名单和入站会话白名单；桥接客户端在发送前还会再次校验目标。

## 已知边界

- Wechaty 与 `wechaty-puppet-wechat4u` 属于社区个人微信协议实现，平台升级可能导致登录
  或收发失效；需在真实账号和测试群验证。
- 入站仅转发文本消息；图片、文件、语音等媒体消息暂不处理。个人微信群入站需要后端配置 `WECHAT_ADMIN_USER_IDS`（或允许全员）及与 `WECHAT_BACKEND_URL` 一致的后端口令。
- 不要把真实 token、二维码、联系人 ID 或聊天内容提交到仓库；生产环境请限制本机端口访问。
