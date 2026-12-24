# 闲鱼店铺客服 · AstrBot 使用指南

**简体中文** · [English](README.en.md)

先在 AstrBot 自带的 WebChat 里模拟一位买家，确认店员可以接管，再决定是否接入真实店铺。试用无需登录闲鱼、接入 QQ 或启动旧版 EXE。AstrBot 负责接收事件、保存会话和调用模型，插件负责闲鱼收发、商品规则和人工接管。

| 你现在有… | 从这里开始 |
| --- | --- |
| Windows x64 电脑 | 下载下方 Windows 版，解压后运行 EXE |
| 项目源码 | 第 1 步，生成插件 ZIP |
| 插件 ZIP | 第 2 步，启动 AstrBot |
| ZIP 和运行中的 AstrBot | 第 3 步，安装插件并绑定运营会话 |
| 已通过模拟验收的实例 | 第 6 步，准备真实店铺 |

插件声明支持 `>=4.30.5,<5`。下文用 Windows PowerShell 和 [uv](https://docs.astral.sh/uv/getting-started/installation/) 演示。离线验证使用 AstrBot 4.30.5 和 Python 3.12，真实通道还需要独立的 Python 3.11 环境。

## Windows 用户从这里开始

1. 在 [GitHub Releases](https://github.com/Whisper7081/OnlineShopAutoResponsor/releases/tag/astrbot-windows-3.0-preview.1) 下载 `backend-3.0-astrbot-win-x64.zip`。将整个压缩包解压到一个新建、可写、路径较短的目录。保留 `backend` 里的所有文件。不要与旧版 `backend-3.0-win-x64.zip` 混用。
2. 双击 `backend/backend.exe`，保持窗口打开。**首次运行需要联网**，随包的 uv 会下载 Python 3.12.14、3.11.16 及锁定的依赖。安装中断时检查网络、磁盘空间和目录权限，重新运行即可。可在 `backend` 目录打开 PowerShell 执行 `.\backend.exe --check` 完成安装和自检，或用 `.\backend.exe --init-only` 只初始化数据和插件。
3. 启动后打开 [本机管理面板](http://127.0.0.1:6185/)，按控制台提示登录并修改密码。闲鱼插件已自动安装，**跳到第 3 步的第 2 项选择模型**。无需再装 Python 或上传插件。此 EXE 使用 AstrBot WebUI，无法连接旧版 Electron 桌面端或提供原 FastAPI 接口。
4. 用 Ctrl+C 停止。以后运行同一份 EXE，保留 `backend/data/` 中的配置、插件和会话。若提示端口冲突，先关闭占用 6185 的旧实例。升级前停机备份数据。启动器保留已有的插件目录，更新插件请使用插件管理页。

## 1. 从源码生成插件 ZIP

在仓库的 `3.0` 目录打开 PowerShell，确认能看到 `scripts` 和 `astrbot_plugin_xianyu_shop` 两个目录，再运行以下命令。

```powershell
uv run --python 3.12 python scripts/package_astrbot.py
```

稍后要上传的文件是 `3.0/dist/astrbot_plugin_xianyu_shop.zip`，同目录有 `.zip.sha256` 校验文件。若本地已有 Python 3.12，也可以运行 `python scripts/package_astrbot.py`。GitHub 的 “Download ZIP” 包含整个仓库，不能直接作为插件上传。

## 2. 启动 AstrBot

已有可用的 AstrBot 可以跳过本步。新装时在仓库外创建独立的运行目录。以下初始化命令只需执行一次，目录已有部署时请沿用原来的启动方式。[AstrBot 安装文档](https://docs.astrbot.app/deploy/astrbot/package.html)

```powershell
$botDir = Join-Path $HOME 'AstrBot-Xianyu'
New-Item -ItemType Directory -Path $botDir -Force | Out-Null
Set-Location $botDir
uv venv --python 3.12 .venv
uv pip install --python .venv/Scripts/python.exe astrbot==4.30.5
.\.venv\Scripts\astrbot.exe init --yes
```

首次启动和后续模拟试用都用下面三行。保持这个窗口运行，示例将管理面板限制在本机。

```powershell
Set-Location (Join-Path $HOME 'AstrBot-Xianyu')
$env:DASHBOARD_HOST = '127.0.0.1'
.\.venv\Scripts\astrbot.exe run
```

打开 [本机管理面板](http://127.0.0.1:6185/)。若已修改端口，以启动信息为准。首次登录按本机终端和页面提示使用初始账号及密码，设置自己的强密码。不要分享包含登录信息的截图。

## 3. 安装插件并绑定运营会话

1. **安装插件。** 在 WebUI 的「插件管理」中选择本地 ZIP 上传，启用「闲鱼店铺客服」。也可在停机时把完整的 `astrbot_plugin_xianyu_shop` 文件夹复制到 `data/plugins/`，再启动。两种方式任选一种。确认 `data/plugins/astrbot_plugin_xianyu_shop/metadata.yaml` 存在。
2. **选择聊天模型。** 在「模型提供商」添加可用的聊天模型，按供应商要求填写服务地址、密钥和模型名。在「配置文件」中选择店铺使用的配置，进入「AI → 模型」，选中该聊天模型并保存。可在 WebChat 单独发送一句虚构的问候，确认有回复。只测试定制转人工时可暂缓配置模型。[WebUI 指南](https://docs.astrbot.app/use/webui)
3. **建立运营会话。** 在 WebChat 新建一个只有值班人员可访问的普通会话，发送 `/sid`。从返回值复制下表的两项，去掉外层的 `「」`。后续所有 `/xy` 命令都要在这个会话中发送。[内置指令](https://docs.astrbot.app/use/command.html)
4. **授权店员。** 在运营会话使用的「配置文件 → 访问控制 → 管理员 → 管理员 ID」中添加自己的 `UID`，保存。管理员拥有其他宿主权限，只授权可信人员。[管理员配置](https://docs.astrbot.app/dev/astrbot-config.html)
5. **添加模拟实例。** 在「机器人」中添加「闲鱼店铺」（`xianyu_shop`）。实例 ID 填 `shop_demo`，通道选 `mock`，`operator_umo` 填刚才复制的完整 UMO。其余保留默认值，保存并启用实例。若看不到「闲鱼店铺」，确认插件已启用后重启 AstrBot。

| `/sid` 返回项 | 填到哪里 | 怎么核对 |
| --- | --- | --- |
| `UID` | 管理员 ID | 标识发指令的人 |
| `UMO` | 闲鱼实例的 `operator_umo` | 标识收通知的会话，形如 `webchat:FriendMessage:…`，保留前缀和所有分隔符，不能只填 Session ID |

另建 WebChat 会话会改变 UMO。若改用外部聊天平台，请选择支持主动发消息的私聊或内部群，在目标会话重新执行 `/sid`。开启群会话隔离时，不同店员的 UMO 可能不同。请逐人核对，避免让买家看到运营通知。

## 4. 模拟一轮咨询

> `mock` 不收发真实闲鱼消息。普通问题仍会调用配置的模型，可能产生费用。请使用虚构内容。

**先试转人工。** 在刚绑定的运营会话中发送以下指令。保留中文问句，确保命中定制规则。

```text
/xy test shop_demo 可以定制吗
```

先看到「模拟消息已入队」，再等标题为 `闲鱼 shop_demo · <ticket> · customization` 的通知。插件会在模拟通道答复「收到您的定制需求，具体要求和能否制作还需要核实。」并暂停自动回复。这一步无需调用模型。

```text
/xy list
```

应看到 `shop_demo <ticket> 人工 customization`。复制其中的 16 位会话编号，替换下面每一行里的 `<ticket>`，不保留尖括号。**一次发一行，等收到回复再发下一行。**

```text
/xy info <ticket>
/xy reply <ticket> 我先核对一下规格。
/xy resume <ticket>
```

依次确认状态为「人工」、收到「人工回复已提交，自动回复保持暂停。」和「已恢复。」。恢复只影响之后的消息。模拟实例始终复用同一位模拟买家和会话，重复演练前如果已暂停，先恢复。

**再试自动回复。** 配好聊天模型后发送下一条咨询。

```text
/xy test shop_demo 你好
```

模型答复通过规则检查后，运营会话会收到带「自动回复」和答复摘要的通知。若再次转人工，运行 `/xy info <ticket>` 查看原因，按第 7 步排查。可以再用 `/xy pause <ticket>` 和 `/xy resume <ticket>` 验证手动切换。

## 5. 店员指令与平台配置

只有匹配 `operator_umo` 的运营会话中的 AstrBot 管理员可以操作。买家发来的斜杠指令不会触发管理操作。`<ticket>` 是会话编号，`<id>` 是平台实例 ID，所有尖括号及其中的占位文字都要替换。

| 指令 | 作用 |
| --- | --- |
| `/xy list` | 列出每个已授权实例最近 15 个活跃会话、编号和状态 |
| `/xy info <ticket>` | 查看自动或人工状态、接管原因和最近一次通知的提交情况 |
| `/xy pause <ticket>` | 暂停整个闲鱼会话的自动回复，作废正在生成的回答 |
| `/xy reply <ticket> <text>` | 向当前买家发送 1 至 200 字的人工回复，保持暂停。真实通道会实际发送 |
| `/xy resume <ticket>` | 恢复自动回复，不补发暂停期间的消息 |
| `/xy item <ticket> <text>` | 用 1 至 2000 字覆盖当前商品的补充资料，同店同商品可复用。模拟问句没有商品编号 |
| `/xy test <id> <question>` | 向指定的模拟实例提交 1 至 500 字的咨询，仅限 `mock` |

| 配置项 | 填写说明 |
| --- | --- |
| `id` | 每个实例使用唯一、固定且不含冒号的 ID。示例为 `shop_demo` 和 `shop_live` |
| `mode` | 默认 `mock`，连接真实店铺时选 `live` |
| `operator_umo` | 默认空。运营指令需要匹配该值，真实模式必填 |
| `provider_id` | 留空跟随 AstrBot 为买家会话选定的聊天模型。固定模型时填已配置的提供商 ID，勿填密钥 |
| `timeout_seconds` | 商品查询和模型生成合计默认 45 秒，范围 5 至 120 秒 |
| `notify_every_message` | 默认关闭。开启后每次咨询都发脱敏摘要。配置了运营会话的模拟实例始终汇报 |
| `cookie_env` | 只填环境变量名，默认 `XIANYU_COOKIE`。多店分别使用如 `XIANYU_A_COOKIE`、`XIANYU_B_COOKIE`，不得填入登录态本身 |

## 6. 接入真实店铺

**先停用同店铺的其他自动回复程序。** 确认有人值守运营会话，并能查看闲鱼实际收件。`live` 会收发真实消息。只使用本人有权管理的店铺。

### Windows EXE 用户

已包含独立 SDK 的安装流程。先停止试用中的 EXE，在 `backend` 目录打开 PowerShell，使用下面的隐藏输入提示提供已授权店铺的完整登录态。凭据要求和注意事项见下方「让 AstrBot 进程读取登录态」。输入完成后直接执行「验证收发与回退」，跳过源码安装步骤。

```powershell
$secret = Read-Host 'XIANYU_COOKIE' -AsSecureString
try {
    $env:XIANYU_COOKIE = [System.Net.NetworkCredential]::new('', $secret).Password
    .\backend.exe
} finally {
    Remove-Item Env:XIANYU_COOKIE -ErrorAction SilentlyContinue
    $secret.Dispose()
}
```

### 安装并检查独立的闲鱼 SDK

按第 2 步部署的用户可在新 PowerShell 中运行下列命令。已有宿主请把第一行改为进入自己的 AstrBot 运行目录。创建 SDK 环境和安装依赖只需执行一次。

```powershell
Set-Location (Join-Path $HOME 'AstrBot-Xianyu')
uv venv --python 3.11 .venv-xianyu
uv pip install --python .venv-xianyu/Scripts/python.exe pyxianyu==1.0.0
$env:XIANYU_PYTHON = (Resolve-Path .venv-xianyu/Scripts/python.exe).Path
& $env:XIANYU_PYTHON -I -B data/plugins/astrbot_plugin_xianyu_shop/_xianyu_worker.py --check
```

看到 `pyxianyu 1.0.0` 说明 SDK 自检通过。此检查不验证登录、网络或消息送达。Linux 的解释器路径为 `.venv-xianyu/bin/python`。使用容器时，解释器和插件都必须能在 AstrBot 容器内部运行。

### 让 AstrBot 进程读取登录态

先停止模拟试用的 AstrBot 进程。长期运行时，建议通过部署环境的密钥管理功能给 AstrBot 注入 `XIANYU_PYTHON`（独立解释器绝对路径）和 `XIANYU_COOKIE`（完整有效的店铺登录态，包含数字 `unb` 和 `_m_h5_tk`，省略 `Cookie:` 前缀）。修改环境后重启宿主。

临时本机试用可以在新 PowerShell 窗口中运行以下命令，只在隐藏输入提示出现后输入登录态。每次从新窗口启动都要重新提供。不要把实际值写在命令、聊天、截图、日志、插件配置或仓库中。

```powershell
Set-Location (Join-Path $HOME 'AstrBot-Xianyu')
$env:DASHBOARD_HOST = '127.0.0.1'
$env:XIANYU_PYTHON = (Resolve-Path .venv-xianyu/Scripts/python.exe).Path
$secret = Read-Host 'XIANYU_COOKIE' -AsSecureString
try {
    $env:XIANYU_COOKIE = [System.Net.NetworkCredential]::new('', $secret).Password
    .\.venv\Scripts\astrbot.exe run
} finally {
    Remove-Item Env:XIANYU_COOKIE -ErrorAction SilentlyContinue
    $secret.Dispose()
}
```

隐藏输入可避免把值写进命令历史。宿主和其中运行的插件仍可读取进程环境变量，请只加载可信插件。插件通过标准输入把登录态交给本机 SDK 子进程。

### 验证收发与回退

1. 在「机器人」中另建 `shop_live`，选择 `live`，填入已验证的 `operator_umo` 和正确的 `cookie_env` 变量名。首次验收建议打开 `notify_every_message`。保存并启用。
2. 用受控买家账号发普通咨询和定制咨询。核对回复是否只到原会话、提醒是否到达指定店员、转人工后是否停止自动发送。用真实会话编号测试人工答复和恢复。`/xy test` 只能发给模拟实例。
3. 在受控环境检查断网重连和发送失败时的行为。若收发异常，立即停用对应实例，人工核对双方记录。回退时先停插件平台，再启动旧版并复核接管状态。升级时先停平台，更新并重载插件，再启用平台。保留宿主数据。

## 7. 常见问题

| 现象 | 处理办法 |
| --- | --- |
| `/sid` 无响应，或 `/xy list` 无结果 | 确认内置指令和 `/` 前缀可用。回到原运营会话重查 UID 和完整 UMO，核对管理员配置、插件及实例是否启用。「暂无活动会话」表示指令已生效，等待新咨询即可 |
| 只看到「已入队」，通知为「待处理」 | 重新打开原 WebChat 会话查看历史。确认运营平台支持主动消息，核对 UMO。「已提交」只表示请求被接受，实际送达仍需核实 |
| `model_unavailable` 或 `price_promise` | 前者先检查聊天模型、提供商 ID、商品查询和超时。后者表示报价或承诺未通过检查。人工核实后回复，再按需恢复 |
| 提示「当前会话没有商品编号」或找不到编号 | `/xy item` 需要带商品编号的咨询。重启后等买家再发消息，再用 `/xy list` 获取当前编号 |
| 实例运行中却没有真实消息 | 核对启动宿主时的两个环境变量、登录态有效期、SDK 自检及平台限制。进程运行状态无法证明已登录 |
| `send_unconfirmed` 或「写出结果未知」 | 保持暂停，先在闲鱼核对是否已发出，再决定是否人工补发。插件不会自动重发结果未知的消息 |

## 数据、隐私与迁移范围

- AstrBot 的 `ConversationManager` 按平台实例、店铺、买家、会话和商品保存上下文。没有商品编号的追问在当前进程内沿用最近商品。人工答复写入历史。插件从最近 20 条记录中取有效对话，调用 `Context.llm_generate` 生成候选文字，检查报价、承诺、敏感信息和暂停状态后再发送，不直接转发工具调用或流式片段。
- AstrBot 插件 KV 保存暂停状态、每个会话最近 1024 条去重标识和商品补充资料。每个实例在内存中保留最多 4096 个回复目标。无编号且无时间的相同消息可能在 60 秒内合并。断电或异常中断后请人工对账。
- 模型和运营会话可能收到脱敏文本，规则无法识别全部个人信息。限制其他插件访问买家消息，妥善管理日志、密钥和会话保留期限。
- 支持文字收发和来图分流。图片需人工核对，暂不识图或发送图片。旧版扫码界面、FastAPI 接口、历史数据、定时学习、看板抓取和个人微信驱动未迁入插件。该目录沿用仓库 MIT 许可。[平台适配器文档](https://docs.astrbot.app/dev/plugin-platform-adapter.html) · [AstrBot v4.30.5 源码](https://github.com/AstrBotDevs/AstrBot/tree/v4.30.5)

## 开发者离线验证

在源代码的 `3.0` 目录使用独立的开发环境运行。宿主集成测试用临时 SQLite 和真实插件管理器、平台管理器及消息处理流程。模型和闲鱼网络由模拟实现替代。宿主环境未安装 SDK 时跳过两项，第二组测试会覆盖它们。

```powershell
uv venv --python 3.12 .venv-astrbot
uv pip install --python .venv-astrbot/Scripts/python.exe astrbot==4.30.5 pytest pytest-asyncio ruff
.\.venv-astrbot\Scripts\python.exe -m pytest -q -o asyncio_default_fixture_loop_scope=function astrbot_tests
.\.venv-astrbot\Scripts\ruff.exe check --config service/pyproject.toml astrbot_plugin_xianyu_shop astrbot_tests scripts/package_astrbot.py
uv venv --python 3.11 .venv-xianyu
uv pip install --python .venv-xianyu/Scripts/python.exe pyxianyu==1.0.0 pytest pytest-asyncio
.\.venv-xianyu\Scripts\python.exe -m pytest -q -o asyncio_default_fixture_loop_scope=function astrbot_tests/test_transport.py
```
