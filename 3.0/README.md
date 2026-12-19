# xianyu-custom-agent 3.0

3.0 是当前唯一开发版本，基于 `2.0/` 的非 Markdown 文件建立。`1.0/` 与 `2.0/` 保持只读，不在其中开发。当前重点是微信发送板块，严格优先采用官方平台能力，不复制个人微信逆向、外挂或模拟客户端方案。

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

完整步骤见 [`STEP.MD`](STEP.MD)。主要顺序是：平台能力边界 → 发送领域模型 → FastAPI 契约 → 安全凭据 → 发送适配器 → 桌面端 → 测试与官方联调。

参考项目 `../ChatGPT-wechat-bot` 已放在仓库外，仅用于调研 Wechaty 的消息事件、登录生命周期、群聊 @ 过滤、私聊/群聊唤醒关键词、上下文隔离与 reset 流程；不直接引入其个人微信接入实现。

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
- [`AGENTS.md`](AGENTS.md)：3.0 协作规则
- [`../日志.md`](../日志.md)：统一交付日志
