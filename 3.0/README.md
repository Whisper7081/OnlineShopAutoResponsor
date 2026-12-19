# xianyu-custom-agent 3.0

3.0 是当前唯一开发版本，基于 `2.0/` 的非 Markdown 文件建立。`1.0/` 与 `2.0/` 保持只读，不在其中开发。当前重点是个人微信号与个人微信群接入：独立 Wechaty 桥接负责扫码登录与消息发送，FastAPI 后端负责通知编排、审计与状态接口。

## 快速开始

后端（Python 3.11+、uv）：

```bash
cd service
uv sync
cp .env.example .env  # 按需配置；不要将密钥提交到仓库
uv run uvicorn main:app --reload --port 10086
```

桌面端（Node.js、pnpm）：

```bash
cd desktop
pnpm install
pnpm dev
```

## 微信发送开发步骤

完整步骤见 [`STEP.MD`](STEP.MD)。主要顺序是：个人微信桥接协议 → 通知领域模型 → FastAPI 状态接口 → 安全凭据 → 发送适配器 → 桌面端 → 离线测试与真实账号联调。

参考项目 `../ChatGPT-wechat-bot` 已放在仓库外，用于调研 Wechaty 的消息事件、登录生命周期、群聊 @ 过滤、私聊/群聊唤醒关键词、上下文隔离与 reset 流程。3.0 已按维护者授权新增 [`wechat-bridge/`](wechat-bridge/README.md) 独立桥接进程，并实现个人微信号/个人微信群的捞人通知。

## 个人微信桥接

个人微信通知需要独立桥接进程并扫码登录，后端只通过本机 HTTP 调用桥接，不在 FastAPI 进程中保存二维码或登录态。配置 `WECHAT_BRIDGE_URL`、`WECHAT_BRIDGE_TOKEN` 和 `WECHAT_NOTIFY_TARGETS`（发送白名单）后，`/api/wechat/status` 返回桥接状态，捞人 / 定制订单 / 告警通知只会发到白名单中的个人微信群或联系人。桌面端设置页的「个人微信配置」Tab 可完成这些配置、刷新状态、启动/停止桥接、打开本机扫码页并退出登录。

详见 [`docs/wechat-personal.md`](docs/wechat-personal.md)。当前已实现后端通知发送、发送白名单硬校验、QQ/企业微信/个人微信共享接管锁、个人微信群/联系人入站指令（`pause` / `resume` / `status` / `reply` / `note` / `copysend` / `help`）和桌面端个人微信配置/状态/控制按钮；登录后可用 `service/scripts/wechat_check.py` 自检发送。真实账号扫码登录与测试群验证仍需后续完成。

## 测试与检查

```bash
cd service
uv run ruff check .
uv run mypy .
uv run pytest
```

```bash
cd desktop
pnpm lint
pnpm tsc --noEmit
pnpm test
```

只运行与改动相关的检查，并在交付时如实说明结果。

## 文档

- [`PROCESS.md`](PROCESS.md)：3.0 当前进度
- [`STEP.MD`](STEP.MD)：微信发送板块总开发步骤
- [`docs/architecture.md`](docs/architecture.md)：系统架构
- [`docs/api-contracts.md`](docs/api-contracts.md)：API 契约
- [`docs/configuration.md`](docs/configuration.md)：配置与密钥
- [`docs/wechat-personal.md`](docs/wechat-personal.md)：个人微信号 / 个人微信群桥接与捞人通知
- [`AGENTS.md`](AGENTS.md)：3.0 协作规则
- [`../日志.md`](../日志.md)：统一交付日志
