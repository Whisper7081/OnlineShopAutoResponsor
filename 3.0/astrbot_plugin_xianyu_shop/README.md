# 闲鱼店铺客服 · AstrBot 插件

在 AstrBot 管理闲鱼会话、选择模型和联系人工客服。已使用 AstrBot 4.30.5、Python 3.12 和独立的 Python 3.11 闲鱼通道做离线验证。首次安装先用模拟通道，准备启用真实通道时再停用同店铺的其他自动回复程序。

## 安装与试用

1. 在上游仓库的 `3.0` 目录运行 `python scripts/package_astrbot.py`。将生成的 `dist/astrbot_plugin_xianyu_shop.zip` 上传至 AstrBot 插件管理，启用插件。也可以把完整插件目录放到宿主的 `data/plugins/` 下再重启。插件目录必须保留 `metadata.yaml`、规则和所有 Python 文件。
2. 在 AstrBot 配置一个聊天模型。添加消息平台“闲鱼店铺”，实例 ID 例如 `shop_demo`。通道选择 `mock`。首次安装如未显示平台，请重启 AstrBot。
3. 选定一个只有店员能访问的 AstrBot 运营会话，将其完整统一消息来源标识填入 `operator_umo`。格式如 `平台实例ID:GroupMessage:会话ID` 或 `平台实例ID:FriendMessage:会话ID`。该平台须支持主动发消息。把负责接管的人员配置为 AstrBot 管理员。
4. 启用模拟实例，在运营会话发送 `/xy test shop_demo 可以定制吗`。应收到带会话编号的定制提醒。发送 `/xy list` 查看人工状态。用 `/xy resume 编号` 恢复后，再试 `/xy test shop_demo 你好`。模拟模式不访问闲鱼，普通问题会调用宿主配置的模型，请使用虚构内容。
5. 升级时先停平台，重载插件后再启用平台。删除旧客户端或清空数据均非必要步骤。

## 运营指令

只有指定运营会话中的 AstrBot 管理员可以执行。买家消息不能执行这些指令。

| 输入 | 作用 |
|---|---|
| `/xy list` | 每个授权实例最近 15 个活跃会话及其编号 |
| `/xy info 编号` | 自动或人工状态、接管原因、最近通知的提交情况 |
| `/xy pause 编号` | 暂停自动发送，作废仍在生成的回答 |
| `/xy reply 编号 内容` | 发送不超过 200 字的人工文字答复，并保持暂停 |
| `/xy resume 编号` | 仅对后续问题恢复自动回复 |
| `/xy item 编号 内容` | 覆盖当前商品的补充资料，最多 2000 字，同店同商品可复用 |
| `/xy test 模拟实例ID 问题` | 通过模拟通道投递一条最多 500 字的咨询 |

通知“已提交”表示宿主接收了通知请求。提醒失败时会记为“待处理”，并写入不含消息正文的警告。请核对运营平台和闲鱼实际收件，尤其是写出结果未知时，系统不会自动重发。

## 启用真实收发

闲鱼 SDK 运行在独立 Python 环境中。宿主和 SDK 的依赖可分别升级。以下命令从 `3.0` 目录执行，使用 Windows PowerShell。

```powershell
uv venv --python 3.11 .venv-xianyu
uv pip install --python .venv-xianyu/Scripts/python.exe pyxianyu==1.0.0
$env:XIANYU_PYTHON = (Resolve-Path .venv-xianyu/Scripts/python.exe).Path
& $env:XIANYU_PYTHON -I -B astrbot_plugin_xianyu_shop/_xianyu_worker.py --check
```

Linux 使用 `.venv-xianyu/bin/python`。容器部署时，独立解释器也要能在 AstrBot 所在的容器内运行。将绝对路径 `XIANYU_PYTHON` 与店铺登录态 `XIANYU_COOKIE` 通过宿主的运行环境或密钥管理注入 AstrBot 进程。不要向聊天、仓库、截图、插件配置或日志写入实际 Cookie。插件会将登录态通过标准输入管道交给本地 SDK 进程。SDK 会使用店铺登录态连接闲鱼接口和消息服务。

| 平台配置 | 默认值与用途 |
|---|---|
| `mode` | 默认 `mock`。完成模拟验收后才切到 `live` |
| `id` | 每家店设置唯一、固定、不含冒号的实例 ID |
| `cookie_env` | 只填变量名，默认 `XIANYU_COOKIE`。多店示例为 `XIANYU_A_COOKIE` 和 `XIANYU_B_COOKIE` |
| `operator_umo` | 真实模式要求配置。停用买家可见的公共群通知 |
| `provider_id` | 留空跟随 AstrBot 当前会话的聊天模型，可以指定宿主已有的提供商 ID |
| `timeout_seconds` | 商品查询和生成合计默认 45 秒，范围 5 至 120 秒 |
| `notify_every_message` | 默认关闭。开启后向运营会话发送脱敏摘要。模拟通道配置了运营会话时自动汇报 |

平台任务运行中只能说明本地收件任务已启动。登录已失效、平台风控和消息格式变化都可能影响收发。上线前用受控账号验证收件、回复目标、运营提醒、暂停恢复、断网重连及写出失败。发现问题先停用该实例。

## 数据与迁移范围

- 消息由平台适配器提交到 AstrBot 事件队列。会话按平台实例、店铺、买家、闲鱼会话及商品划分。缺少商品编号的追问在当前进程内沿用同一会话最近的商品。人工暂停对整个闲鱼会话生效。
- 使用宿主 ConversationManager 保存对话，提供商由宿主选择。每次取最近 20 条有效上下文，调用 `Context.llm_generate` 生成候选文字，禁用工具及分段直发。只有通过报价、承诺、隐私及暂停复查的答复才可发送。人工答复直接作为客服消息写入宿主历史。
- 转人工状态、最近 1024 条消息的去重标识与商品补充资料存于 AstrBot 插件 KV。回复目标在内存中限存 4096 个会话，重启后须等新消息建立路由。无编号且无时间的相同消息可能在 60 秒内合并。未处理完即断电时需人工核对。
- 模型和运营会话可见脱敏后的对应内容，文本规则无法识别所有个人信息。AstrBot 日志、密钥、模型及会话保留策略由部署者管理。不要让非必要插件处理此平台的买家消息。
- 实现了闲鱼文本收发和来图分流。图片内容由人工核对，没有启用识图与出站发图。旧客户端的扫码界面、FastAPI 接口、历史数据、定时学习、看板抓取和个人微信驱动不随插件迁移。旧版 EXE 与本插件不需要同时启动。回退时先停插件平台，再启动旧版并确认人工接管状态。
- 该目录沿用仓库 MIT 许可。平台扩展机制见 [AstrBot 官方文档](https://docs.astrbot.app/dev/plugin-platform-adapter.html)，实现和测试对照 [AstrBot v4.30.5](https://github.com/AstrBotDevs/AstrBot/tree/v4.30.5)。

## 开发验证

从 `3.0` 目录运行，在开发环境和独立 SDK 环境分别验证。

```powershell
uv venv --python 3.12 .venv-astrbot
uv pip install --python .venv-astrbot/Scripts/python.exe astrbot==4.30.5 pytest pytest-asyncio ruff
.venv-astrbot/Scripts/python.exe -m pytest -q -o asyncio_default_fixture_loop_scope=function astrbot_tests
.venv-astrbot/Scripts/ruff.exe check --config service/pyproject.toml astrbot_plugin_xianyu_shop astrbot_tests scripts/package_astrbot.py
uv pip install --python .venv-xianyu/Scripts/python.exe pytest pytest-asyncio
.venv-xianyu/Scripts/python.exe -m pytest -q -o asyncio_default_fixture_loop_scope=function astrbot_tests/test_transport.py
```

宿主集成测试使用临时目录和 SQLite，加载真实插件管理器、平台管理器、唤醒与处理阶段。外部模型和闲鱼网络用模拟实现，未安装 SDK 时主环境会跳过两项，第二组命令补测。
