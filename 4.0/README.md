# xianyu-custom-agent 4.0

`4.0/` 是基于 `3.0/` 复制建立的版本（`3.0/` 保留为在用版本，`1.0/` 与 `2.0/` 只读保留）。

项目由 **Python / FastAPI 后端**（`service/`）和 **Electron + React 桌面端**（`desktop/`）组成，面向闲鱼客服场景提供多渠道消息接入、自动回复、硬护栏拦截、人工接管与防冲突、本地知识学习与运维监控。

> **4.0 变更说明**：
> - **彻底移除个人微信**：已删除 `service/wechat/`、`service/wechat_pc/`、`wechatauto-replica` 可选依赖、`GET /api/wechat/status`、`WECHAT_*` 配置与校验、设置页「个人微信配置」Tab、总览页个人微信卡片与统计以及相关文档与测试。
> - **保留渠道**：仅保留 **闲鱼（`xianyu`）+ QQ 官方 Bot（`qq`）+ 企业微信（`wecom`）** 三大平台，核心架构（UMO + `AdapterManager` + `UnifiedPipeline` + 受控 Tool-Calling Agent + 护栏审计 + 桌面端安全存储）保持不变。
> - **保留防站外引流护栏**：`agent/guard.py`、`agent/rules.py`、`agent/reply-rules.md` 与 `monitor/anomalies.py` 中用于拦截买家/AI 引导「加微信」等站外交易的规则完整保留。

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
pnpm build
```

按改动范围运行相关检查，并在交付时如实记录结果。

## 核心文档索引

| 文档 | 内容 |
|---|---|
| [`AGENTS.md`](AGENTS.md) | 4.0 协作规则、安全红线与架构分层约束 |
| [`PROCESS.md`](PROCESS.md) | 4.0 开发进度与变更记录 |
| [`KNOWLEDGE.md`](KNOWLEDGE.md) | 领域知识、业务规则、术语表与关键决策 |
| [`TECH.md`](TECH.md) | 技术栈、分层架构、模块表与 AstrBot 改造规格 |
| [`docs/architecture.md`](docs/architecture.md) | 运行结构与消息主链路 |
| [`docs/api-contracts.md`](docs/api-contracts.md) | FastAPI `/docs` 契约说明 |
| [`docs/configuration.md`](docs/configuration.md) | 环境变量与 `safeStorage` 密钥说明 |
| [`docs/desktop-development.md`](docs/desktop-development.md) | 桌面端进程边界与安全约定 |
| [`docs/qq-bot.md`](docs/qq-bot.md) | QQ 官方 Bot 接入说明 |
| [`docs/wecom-integration-design.md`](docs/wecom-integration-design.md) | 企业微信接入设计说明 |
| [`../日志.md`](../日志.md) | 全仓库统一交付日志 |
