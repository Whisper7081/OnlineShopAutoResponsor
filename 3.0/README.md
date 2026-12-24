# xianyu-custom-agent 3.0

**AstrBot** · [中文使用指南](astrbot_plugin_xianyu_shop/README.md) · [English setup and operations guide](astrbot_plugin_xianyu_shop/README.en.md)

**Windows x64**　从 [GitHub Releases](https://github.com/Whisper7081/OnlineShopAutoResponsor/releases/tag/astrbot-windows-3.0-preview.1) 下载 `backend-3.0-astrbot-win-x64.zip`，完整解压后运行 `backend/backend.exe`。首次启动需联网安装依赖。打开 [本机 WebUI](http://127.0.0.1:6185/) 设置模型和运营会话。已有 AstrBot 可直接上传同一版本的 `astrbot_plugin_xianyu_shop.zip`。

**Windows x64**　[Download the AstrBot build](https://github.com/Whisper7081/OnlineShopAutoResponsor/releases/tag/astrbot-windows-3.0-preview.1), extract the full archive and run `backend/backend.exe`. First launch requires internet access. Open the [local WebUI](http://127.0.0.1:6185/) to configure a model and staff chat. For an existing AstrBot installation, upload `astrbot_plugin_xianyu_shop.zip` instead.

构建 Windows 版见 [启动器构建说明 / Windows build instructions](scripts/astrbot_windows/README.md)。

3.0 是当前开发版本。闲鱼客服的新后端使用 [AstrBot 原生插件](astrbot_plugin_xianyu_shop/README.md)。AstrBot 接收消息、管理会话与模型，插件处理闲鱼接入、商品规则、人工接管和运营通知。首次使用请先在模拟通道验收。

在本目录运行 `python scripts/package_astrbot.py` 生成 `dist/astrbot_plugin_xianyu_shop.zip`，通过 AstrBot 插件管理上传。不要把整个仓库作为单个插件安装。真实通道切换前请停掉原程序，避免同一店铺出现两个回复者。

原 Electron 桌面端及配套的 FastAPI 服务保留用于回退，以下为这套旧版的运行说明。两条运行路径各自独立。

## 旧版桌面端快速开始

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

参考项目 `../ChatGPT-wechat-bot` 已放在仓库外，仅作历史调研。个人微信改为 [`service/wechat_pc/`](service/wechat_pc/) 直连本机微信 4.x 客户端（读取本地库 + UI 发送），网页版桥接与 `wechaty*` 依赖已删除。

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
