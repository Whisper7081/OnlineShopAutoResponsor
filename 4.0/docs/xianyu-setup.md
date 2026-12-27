# 闲鱼接入准备：Cookie 登录与真实推送探测

> 结论先行：闲鱼通道（`pyxianyu`）要求「浏览器登录态 + 手动粘贴 Cookie」。本项目**不提供扫码登录**，
> 首次接入分两步：① 用 `scripts/xianyu_login.py` 把 Cookie 存进 Windows 系统钥匙串；
> ② 用 `scripts/xianyu_probe.py` 收几条真实推送，校准我们目前「猜」的推送字段路径。
> 这两步都在**用户自己的机器、自己的账号**上手动执行，脚本不自动开浏览器、不自动扫码。

## 1. 前置条件

- **Windows**：Cookie 存 Windows Credential Manager（`service/xianyu/credentials.py`）；
  非 Windows 平台上 `default_secret_store()` 会显式报错，不允许静默降级为明文。
- **先把可选依赖装上**（`pyxianyu` 不在默认依赖里，避免污染核心链路）：

  ```powershell
  cd service
  uv sync --extra xianyu
  uv run python -c "import pyxianyu; print(pyxianyu.__version__)"   # 期望 1.0.0
  ```

- **再把后端切到真实通道**（`service/.env`，或进程环境变量）：

  ```ini
  XIANYU_BACKEND=pyxianyu
  ```

  `XIANYU_BACKEND=mock`（默认值）时服务只跑假通道，不会连真实闲鱼。

- **在 `service/` 目录下用 `uv` 运行**（沙箱/受限环境下 `uv` 的缓存目录需重定向）：

  ```powershell
  cd service
  $env:UV_CACHE_DIR='<仓库根>\.uv-cache'
  $env:UV_PYTHON_INSTALL_DIR='<仓库根>\.uv-python'
  $env:UV_LINK_MODE='copy'
  uv run python -c "import pyxianyu; print(pyxianyu.__version__)"   # 期望 1.0.0
  ```

- 一个已登录 `www.goofish.com` 的浏览器（建议专号专用，别用主账号做 spike）。
- 网络能直连 `goofish.com`（`pyxianyu` 只请求 `*.goofish.com` 官方域名，不经过任何第三方）。

## 2. 首次登录：把 Cookie 存进系统钥匙串

### 2.1 从浏览器取 Cookie

1. 用浏览器打开 <https://www.goofish.com> 并完成登录（扫码或账号密码都行）。
2. 按 `F12` 打开开发者工具，切到 **Network（网络）** 面板。
3. 刷新页面，点任意一个 `goofish.com` 的请求（例如文档类 XHR）。
4. 在 **Headers → Request Headers** 里找到 **`Cookie`**，复制它的完整值（很长，必须全量）。
   - 不要用控制台 `document.cookie`：`HttpOnly` 的键（包括部分登录态）拿不到。
   - 不要复制 `Set-Cookie`（响应头）里的内容，那是另一份格式。

> **Chrome / Edge 用户**（Chromium 内核，最顺手的路径）：在 Network 列表里右键那个
> `goofish.com` 请求 → **Copy → Copy as cURL (bash)**，粘贴到文本编辑器里，
> `-H 'cookie: ...'` / `-H 'Cookie: ...'` 后面的整串就是完整 Cookie（包含 `HttpOnly` 键）。
> 这样能绕开 DevTools 面板对超长 Cookie 的省略显示（面板里偶尔会显示成 `…` 截断）。
> 不要用 "Copy as fetch"，那是把 Cookie 放进 JS 里，容易和 `document.cookie` 一样漏键。
> 注意只能是 `*.goofish.com` 的请求，别用 `taobao.com` 的（Cookie 域不同）。

### 2.2 保存

```powershell
cd service
uv run python scripts/xianyu_login.py
```

脚本会打印操作指引 → 提示粘贴（**输入不回显**，粘贴后回车）→ 解析并检查 `unb` / `_m_h5_tk`
是否齐全 → 用一次真实 mtop 登录请求验证 → 验证通过才写入钥匙串。成功输出示例（假值）：

```text
Cookie（脱敏）：[脱敏] unb=2200***(13字符), _m_h5_tk=abcd***(32字符)（共 2 项，原文 156 字符）
正在用一次真实登录请求校验 Cookie ...
[成功] 已存入系统钥匙串（凭据名 xianyu:cookie）。
当前登录用户 unb（脱敏）：[脱敏] unb=2200***(13字符)（共 1 项，原文 17 字符）
```

要点：

- 凭据名固定为 `xianyu:cookie`（`XIANYU_COOKIE_SECRET`），**不写入** `.env`、日志或数据库。
- 验证失败（`[失败] Cookie 无效或已过期`）时**不会落盘**，重新登录后复制新 Cookie 即可。
- 终端上只出现脱敏结果：每个值最多露前 4 位，短值完全不露，另附长度便于判断是否复制完整。
- 交互终端下输入不回显；若 stdin 被重定向（管道/CI），脚本会先提示「无法隐藏回显」再直接读取一行，
  避免在无控制台环境里卡住。
- 记忆点：`unb` = 闲鱼登录用户 ID；`_m_h5_tk` = mtop 签名 token。缺任一都无法登录/签名。

## 3. 校验与清除

```powershell
# 校验已保存的 Cookie 是否仍然有效（会联网请求一次闲鱼接口）
uv run python scripts/xianyu_login.py --check

# 从钥匙串删除（重新登录前可先清掉旧值）
uv run python scripts/xianyu_login.py --clear

# 仅调试：Cookie 只放进程内存，不持久化，退出即丢（不写钥匙串）
uv run python scripts/xianyu_login.py --store memory
```

`--check` 成功示例（假值）：

```text
Cookie（脱敏）：[脱敏] unb=2200***(13字符), _m_h5_tk=abcd***(32字符)（共 2 项，原文 156 字符）
正在用一次真实登录请求校验 Cookie ...
[成功] Cookie 有效：已取得 accessToken，登录态可用于 pyxianyu。
当前登录用户 unb（脱敏）：[脱敏] unb=2200***(13字符)（共 1 项，原文 17 字符）
```

退出码约定：`0` 成功；`1` Cookie/数据问题（不含网络）；`2` 钥匙串不可用或写入失败。
网络异常会单独提示「网络异常，无法完成校验」，**不代表** Cookie 已失效。

## 4. 真实推送探测（spike）

### 4.1 为什么需要

当前实现对闲鱼 WebSocket 推送结构的假设来自 `pyxianyu` 的现有实现，没有官方文档：

| 假设字段路径 | 含义 |
|---|---|
| `payload["1"]["2"]` | cid（会话 id） |
| `payload["1"]["10"]["senderUserId"]` | 发送者 id |
| `payload["1"]["10"]["reminderTitle"]` | 发送者昵称 |
| `payload["1"]["10"]["reminderContent"]` | 文本内容 |
| `payload["1"]["10"]["reminderContentType"]` | 内容类型 |

这些**必须用真实推送校准**。probe 脚本就是用来收几条真实推送、看实际字段名到底长什么样。

### 4.2 用法

先确保第 2 步已保存 Cookie（probe 只从钥匙串读，不接受命令行传 Cookie，避免进 shell 历史）。

```powershell
cd service
uv run python scripts/xianyu_probe.py                # 收 3 条后退出（默认）
uv run python scripts/xianyu_probe.py --limit 5      # 收 5 条
uv run python scripts/xianyu_probe.py --limit 1 --timeout 30
uv run python scripts/xianyu_probe.py --output .\data\my-probe.json
```

- `--limit`：收到多少条**真实推送**后退出（默认 3）。
- `--timeout`：最长等待秒数（默认 180；`0` 表示一直等）。超时即退出，已收到的记录照常写出。
- `--output`：脱敏 JSON 输出路径，默认 `service/data/xianyu-probe.json`（该目录已在 `.gitignore`）。

运行期间脚本会：以你的账号连上闲鱼 WebSocket（只注册、不回复）→ 打印每条推送的
「cid / 发送者 / 昵称 / 内容类型 / 字段假设命中情况」→ 把**脱敏后的原始结构**写进 JSON。
不会修改任何服务端数据，也不会自动发消息。

### 4.3 输出怎么看

每条推送打印成一段，形如（假值）：

```text
[1/3] 解码方式=json
  cid=2200***
  发送者=1112***  昵称=***
  内容类型=1（文本（推测））
  文本=你好，能***
  字段假设：cid=命中  senderUserId=命中  senderNick=命中  text=命中  contentType=命中
```

- **解码方式**：
  - `json` —— 推送里是明文 JSON；
  - `decrypt(msgpack)` —— 推送是加密的（base64 + msgpack），已用 `pyxianyu.decrypt` 解出；
  - `失败` —— 两条路都没解出来，此时 `decode.error` 会给出原因（这一步失败也要把 JSON 留好，
    说明平台换了加密格式，需要补 decrypt 分支）。
- **命中/缺失**：逐条对照第 4.1 节的假设路径；`缺失` 表示真实 payload 里没有该路径（或值不是字符串）。
- JSON 顶层字段：

| 字段 | 含义 |
|---|---|
| `generatedAt` | 生成时间（UTC ISO） |
| `pyxianyuVersion` | 探测时使用的 pyxianyu 版本 |
| `requestedLimit` / `received` | 目标条数 / 实际收到条数 |
| `decodeFailures` | 解码失败的条数 |
| `ignoredFrames` | 不是推送帧（心跳/注册回执等）而跳过的条数 |
| `fieldAssumptions` | 每条假设路径在本批数据里是否命中过（`foundInProbe`） |
| `messages[]` | 每条推送的 `decode` / `parsed` / `payloadMasked` / `envelopeMasked` |

- `parsed` 是脚本按假设路径解析出的结果（已脱敏），`payloadMasked` 是**真实结构**（已脱敏），
  两者对不上就说明假设路径需要改。
- `envelopeMasked` 是外层信封（`lwp` / `headers` / `body` 骨架），内层 `data` 原文已被替换成
  占位符，避免把 base64 原文写进文件。

**脱敏规则**（两层：Cookie 与 payload 各自脱敏）：

- Cookie：只出现在终端，且一律经过 `mask_cookie_string`（前 4 位 + `***` + 长度），永不打印完整值。
- payload：`senderUserId` / `cid` / 昵称 / 文本内容，以及任何键名含 `url` / `token` / `cookie` /
  `secret` 的字段，替换为「前 4 位 + `***`」；不比 4 位长的值完全不露；保留全部键名与嵌套结构。
- 即便已脱敏，JSON 里仍有平台内 ID 的前 4 位，属于账号相关数据：**不要提交进仓库、不要发到公开渠道**。

### 4.4 拿到结果之后

- 若 5 条假设全部 `命中`：说明当前解析逻辑与真实推送一致，适配层可以按这些路径实现。
- 若有 `缺失`：把 `service/data/xianyu-probe.json` 交给开发，按 `payloadMasked` 里的真实键名
  修正 `service/xianyu/` 适配层的解析路径，然后重新跑 probe 复核。
- 若 `decodeFailures > 0`：平台推送格式变了（可能换成新加密），需要补 decrypt 分支，而不是改字段名。

## 5. 安全说明

1. **Cookie 只在系统钥匙串**：`xianyu:cookie` 一条记录；不写入 `.env`、日志、审计 JSONL 或数据库。
2. **日志与终端一律脱敏**：任何回显都经过 `mask_cookie_string`；异常消息只出现「缺哪个键」，
   不出现任何 Cookie 值（`credentials.py` 的异常同样只带凭据名与 Win32 错误码）。
3. **不把 Cookie 当参数传**：登录脚本用无回显输入；probe 只从钥匙串读。避免进 shell 历史、
   进程列表、CI 日志。
4. **泄露后的重置流程**：
   1. 在浏览器打开 <https://www.goofish.com>，退出登录（或修改密码，旧会话会失效）；
   2. `uv run python scripts/xianyu_login.py --clear` 删除钥匙串里的旧值；
   3. 重新登录并复制新的 Cookie，再执行一次登录脚本。
5. **不要在 CI / 共享机器上跑登录脚本**；spike 建议用小号，出事只损失小号。
6. `service/data/` 与 `*.jsonl` 已在 `.gitignore`，probe 结果与审计日志默认不入库。

## 6. 已知限制

- **账号风控**：频繁登录、多设备/异地登录、短时间大量请求都可能触发闲鱼风控（限流、降级、踢登录）。
  spike 请控制频率，不要拿主账号反复试。
- **登录态会过期**：`_m_h5_tk` 由服务端轮换，长时间运行需要重新保存 Cookie 或依赖 pyxianyu 的
  token 刷新；多进程共用同一 Cookie 可能互相踢下线。当前项目没有做自动续期。
- **推送可能加密**：主动推送可能是 base64 + msgpack（`pyxianyu.decrypt`），本 probe 已同时支持
  明文 JSON 与加密两条路径；若平台升级加密方式，需要补新的 decrypt 分支。
- **字段名不稳定**：推送结构是逆向结论，平台升级后可能变。字段缺失时先重跑 probe，不要靠猜。
- **钥匙串单条上限**：Windows Credential Manager 单条 Blob 上限 2560 字节（UTF-16LE 编码后）。
  Cookie 超长会写入失败并给出明确报错，此时需要精简 Cookie 或改用其它存储方案（当前未实现）。
- **无桌面/无交互环境**（部分沙箱、CI、服务账号）可能拒绝访问 Credential Manager，脚本会报错而不是降级明文。
- **probe 只验证「收」**：能收到推送不代表能发回复；发送能力属于适配层，需要另外验证。
- **不会自动扫码**：`pyxianyu` 没有登录二维码接口，本项目也不引入扫码自动化，登录就是手动粘 Cookie。

## 7. 常见问题

| 现象 | 原因 / 处理 |
|---|---|
| `Cookie 缺少闲鱼登录必需字段：unb` | 没登录或复制了别的域名的 Cookie；回 `www.goofish.com` 重新复制 |
| `Cookie 缺少闲鱼登录必需字段：_m_h5_tk` | 复制的不是普通页面请求的 Cookie，换一个 XHR 请求再复制 |
| `Cookie 格式不正确` | 复制成了 `Set-Cookie` 或只复制了片段；重新复制完整请求头 |
| `Cookie 无效或已过期` | 登录态已失效；重新登录后保存 |
| `网络异常，无法完成校验` | 代理/网络问题；先确认能打开 `goofish.com` |
| `--check` 报 `钥匙串里没有闲鱼 Cookie` | 还没跑登录脚本，或跑在了别的 Windows 用户下 |
| probe 一直等不到推送 | 用另一个账号给这个账号发一条私信；或调大 `--timeout` |
| probe 报 `连接/接收闲鱼推送失败` | Cookie 失效、被风控或网络不通；先用 `--check` 排除 Cookie 问题 |
| `字段假设：xxx=缺失` | 真实结构变了，把 probe JSON 交给开发更新解析路径 |

## 8. 与主服务的关系

- 真实通道实现已落地：`service/xianyu/pyxianyu_channel.py`（`PyxianyuChannel`），它是**唯一**
  import `pyxianyu` 的地方；Agent 逻辑只依赖 `xianyu/protocol.py` 的 `XianyuChannel` 协议。
- 启动时由 `XIANYU_BACKEND` 决定用哪个实现：`mock` → 假通道；`pyxianyu` → 真实通道，
  从 `default_secret_store().get(XIANYU_COOKIE_SECRET)` 读 Cookie，再交给 `pyxianyu`。
  **不存在从 `.env`/文件读 Cookie 的路径**。
- 消息流：WebSocket 推送 → `PyxianyuChannel` 解析成 `InboundMessage` → `worker.py` 的
  `InboundWorker` → `pipeline.SupportAgent`（幂等 → 状态机 → 护栏 → 发送/降级）。
- 发送：复用同一条 WebSocket（`send_msg`），需要「该买家至少来过一条消息」才有会话记录可回；
  连接断开时发送会抛 `PyxianyuChannelError`，由管线降级为人工接管。
- 商品详情：`PyxianyuChannel.get_item_info()` 调 `XianyuApis.get_item_info()`，映射不到的字段留空，
  不猜。
- 仍需用 `scripts/xianyu_probe.py` 校准的假设（见 §4）：推送字段路径、平台是否下发稳定消息 ID、
  会话所属商品 ID 的字段位置。
- 库自带的 `handle_message` 是"复读"演示，我们在 `PyxianyuChannel` 里通过子类覆盖，
  不会回复任何内容给买家。
