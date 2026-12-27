# xianyu-custom-agent 3.0

`3.0/` 是本仓库当前**唯一活跃开发版本**（基于 `2.0/` 非 Markdown 文件建立，`1.0/` 与 `2.0/` 只读保留）。

项目由 **Python / FastAPI 后端**（`service/`）和 **Electron + React 桌面端**（`desktop/`）组成，面向闲鱼客服场景提供多渠道消息接入、自动回复、硬护栏拦截、人工接管与防冲突、本地知识学习与运维监控。

> **重要变更说明**：
> - **个人微信**：网页版 Wechaty 桥接已退役删除，已切换为 [`service/wechat_pc/`](service/wechat_pc/) 直连本机微信 4.x 客户端（本地库轮询读取 + UIA/OCR 发送），详见 [`docs/wechat-pc-integration-design.md`](docs/wechat-pc-integration-design.md)。
> - **架构演进**：基于现有 `core/channel.py` 与 `agent/` 骨架，正在按 3 阶段推进 AstrBot 风格 Agent 驱动架构改造（见 [`TECH.md`](TECH.md)）。

## 快速开始

### 后端（Python 3.11+ / uv）

```bash
cd service
uv sync
cp .env.example .env  # 按需配置；不要提交密钥
$env:LOCAL_API_TOKEN = "<随机长令牌>"   # 独立启动后端必须设置；桌面端由主进程自动注入
uv run uvicorn main:app --reload --port 10086
```

默认 `XIANYU_BACKEND=mock`，无需真实闲鱼登录态即可运行离线流程与测试。
本地 HTTP API 默认开启 token 校验（`/healthz` 与平台回调除外）；仅本机开发/测试可显式设置
`LOCAL_API_AUTH_ENABLED=false` 关闭。QQ 回调地址校验（op=13）还要求配置 `QQ_VALIDATION_TOKEN`
并随请求携带匹配令牌，详见[配置与密钥](docs/configuration.md)与[QQ 接入](docs/qq-bot.md)。

### 桌面端（Node.js / pnpm）

```bash
cd desktop
pnpm install
pnpm dev
```

桌面端敏感配置经 Electron `safeStorage` 加密存储，通过环境变量注入后端；渲染进程不接触密钥。

## 验证与检查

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

按改动范围运行相关检查，并在交付时如实记录结果。

## 核心文档索引

| 文档 | 内容 |
|---|---|
| [`AGENTS.md`](AGENTS.md) | 3.0 协作规则、安全红线与架构分层约束 |
| [`PROCESS.md`](PROCESS.md) | 3.0 开发进度（已实现 / 待验证 / AstrBot 规划中） |
| [`KNOWLEDGE.md`](KNOWLEDGE.md) | 领域知识、业务规则、术语表与关键决策 |
| [`TECH.md`](TECH.md) | 技术栈、分层架构、模块表与 AstrBot 4 大模块改造规格 |
| [`STEP.MD`](STEP.MD) | 个人微信板块分步历史与待办 |
| [`docs/architecture.md`](docs/architecture.md) | 运行结构与消息主链路 |
| [`docs/api-contracts.md`](docs/api-contracts.md) | FastAPI `/docs` 契约说明 |
| [`docs/configuration.md`](docs/configuration.md) | 环境变量与 `safeStorage` 密钥说明 |
| [`docs/desktop-development.md`](docs/desktop-development.md) | 桌面端进程边界与安全约定 |
| [`docs/wechat-pc-integration-design.md`](docs/wechat-pc-integration-design.md) | 本机微信 4.x 接入设计与风控说明 |
| [`../日志.md`](../日志.md) | 全仓库统一交付日志 |
