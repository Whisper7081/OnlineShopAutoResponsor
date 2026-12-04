# 开发优先级计划

> 结论先行：先做**「一条能跑通、能被人工随时掐断的合规回复闭环」**，再做**「人工接管与通知」**，最后做**「经营总结与看板」**。
> 排序依据是**风险**（外部依赖不可控、对外沟通不可撤销），不是按模块清单从上往下抄。

## 1. 排序原则

1. **先验证不可控的外部依赖**：闲鱼侧只能走社区逆向的 `pyxianyu`（账号风控 + 登录态），QQ 官方 Bot 主动消息有条数额度。这两件事不是写代码能解决的，必须最早拿到真实结论。
2. **先立护栏，再接真实通道**：规则加载、审计日志、会话状态机、回复前校验属于"防事故基础设施"。一条发出去的错话收不回来，护栏越晚补，返工面越大。
3. **核心链路与可选增强解耦**：流量/销量看板是二期 `@experimental`，只读、不驱动决策，绝不阻塞主链路。
4. **每层可独立验收**：假通道能跑通全流程，真实通道到时只替换一个实现（`XianyuChannel` 协议），业务逻辑零改动。

## 2. P0（第 1 周）— 最小合规回复闭环

| 次序 | 模块 | 关键产出 | 验收标准 |
|---|---|---|---|
| 0 | **通道可行性 spike** | 一次性脚本：`pyxianyu` 登录 → 收 1 条私信 → 发 1 条回复（用小号） | 能收到真实消息、能发出、Cookie 落到系统钥匙串，不进 `.env`/日志 |
| 1 | **配置与密钥** | `Settings` 全量外部化 + `.env.example` + 启动校验 | 缺 `LLM_API_KEY` 时启动失败且报错明确，不静默降级 |
| 2 | **回复规则加载** | `load_reply_rules()`、sha256 版本标识 | 删掉 `agent/reply-rules.md`，服务必须起不来 |
| 3 | **会话状态机** | `auto/paused/closed`、paused 期间缓冲、状态切换审计 | paused 后自动回复为 0；resume 带回最近 10 条上下文 |
| 4 | **LLM + 回复护栏** | httpx 客户端（重试≤3）+ `check_reply()` 拦截价格/交期/绝对化/隐私/线下交易 | 违规输出不外发，改为停止自动回复 + 人工接管 |
| 5 | **管线幂等** | 同一 `msg_id` 只外发一次 | 同一条消息重放 100 次，外发次数恒为 1 |
| 6 | **假通道端到端** | `MockXianyuChannel` + 模拟入站接口 | 不依赖真实账号即可全流程测试 |

**M1 验收（第 1 周末）**：真实买家 1 条消息 → 生成 1 条合规回复 → 审计可查 → 一键暂停立即生效。

> 为什么先不做桌面端：桌面端只是壳。注册 Electron 需要下载二进制，而本机 GitHub 被 TLS 中间人拦截（见 §7），会无谓阻塞业务验证。先用「模拟入站接口 + FastAPI」跑通全部业务，桌面端在 P1 只做三个视图（暂停开关、审计流、登录引导）。

## 3. P1（第 2 周）— 人工接管与通知（价值兑现最快）

- **QQ Bot 封装**：token 缓存、发送失败重试 ≤3 次、失败也落审计（`service/qq/`）
- **群指令**：`resume/pause/status {buyer_id}` + `QQ_ADMIN_USER_IDS` 白名单；非白名单只忽略并告警
- **三条通知链路**：捞人报告、定制订单转发（图片+昵称+商品ID）、异常告警（仅告警不处置）
- **桌面端最小壳**：暂停开关、审计日志流、扫码登录引导 → 写入系统钥匙串
- **口径一致**：`resume` 后必须引用最近一条真人回复作为基准，不得与真人口径矛盾

**M2 验收**：真人介入 → QQ 指令恢复 → 自动回复与真人已说的话不冲突、不重复。

## 4. P2（第 3 周）— 经营侧能力

- **每日总结**：订单数/待发货/工单/销售额，来源只能是订单消息 + 本地数据库聚合（**不得声称来自闲鱼官方 API**）
- **异常识别**：退款不退货、虚假物流、辱骂骚扰、脱离平台交易等信号组合，仅告警
- **议价频率**：同一买家 24h 超 3 次向群里发低频告警
- **高频问题聚合**：从审计日志反挖规则与商品详情缺口

## 5. P3（二期 / `@experimental`）

- **看板抓取**：Playwright 抓鱼小铺看板，独立进程运行，失败不影响主链路，数值标注「抓取值」
- 只读，不驱动任何自动决策

## 6. 当前进度（截至 2026-12-04）

**环境**：`uv` + 受管 CPython 3.11.17（缓存与解释器都放在仓库内 `.uv-cache/`、`.uv-python/`）；fastapi 0.165、pydantic 2.14、pydantic-settings、redis 8.2、httpx 0.29、tenacity、pytest 9.2、fakeredis、ruff 0.17、mypy 2.4 已装。

**代码（`service/`）**：
- `config.py` — 全量环境变量配置 + 启动期校验
- `core/audit.py` — `AuditEntry` / `AuditSink` / JSONL 审计落盘 / 内存审计（测试用）
- `agent/rules.py` — 规则加载（缺失即失败）+ system prompt 边界声明
- `agent/guard.py` — 回复护栏（价格/交期/绝对化/隐私/线下交易/退款责任/超长/空）
- `agent/llm.py` — OpenAI 兼容 httpx 客户端（重试、错误分类）
- `session/` — `models` / `store`（内存 + Redis）/ `machine`（状态机 + 缓冲 + 审计）
- `xianyu/protocol.py` — 通道协议与 `ItemInfo` / `InboundMessage`；`xianyu/mock.py` — 假通道
- `pipeline.py` — 幂等 → 状态 → 定制话术 → 生成 → 护栏 → 发送/降级 的完整链路
- `main.py` — FastAPI 入口 + `/healthz` + 模拟入站/入队 + 暂停/恢复/查询 + `/api/xianyu/status`
- **P1 已落地（真实通道）**：
  - `xianyu/credentials.py` — Windows Credential Manager（ctypes 直连 advapi32，真机 set/get/delete 已验证）
  - `xianyu/cookie_tools.py` — Cookie 解析/校验/脱敏（日志永不输出完整值）
  - `xianyu/pyxianyu_channel.py` — 真实通道，**唯一** import `pyxianyu` 处；推送解析、`get_item_info` 映射、同连接发送
  - `worker.py` — `InboundWorker`：通道消息流 → 管线，单条失败落审计并继续
  - `scripts/xianyu_login.py` / `scripts/xianyu_probe.py` — 首次登录（存钥匙串）与真实推送探测（校准字段）
  - `docs/xianyu-setup.md` — 接入手册
- **多供应商 LLM 已落地（可切换 + 自动故障转移）**：
  - `agent/providers.py` — `ProviderSpec` / `ProviderRegistry`：按 `priority` 依次尝试、失败自动换下一家、
    运行时 `activate()` 切换、懒创建客户端、失败摘要不含密钥
  - `config.py` — `LLM_PROVIDERS_JSON`（兼容短名 `LLM_PROVIDERS`）、`LLM_PROVIDER`、`LLM_EXTRA_BODY`
  - `main.py` — `GET /api/llm/providers`（各家的 model/active/failures/last_error）、`POST /api/llm/switch`
  - `scripts/llm_check.py` — 一条命令自检每家 key 是否连通（401→鉴权失败、超时→超时，退出码 0/1/2）
  - `docs/llm-providers.md` — 5 家厂商 `base_url`/模型名对照、切换语义、成本估算、排障
- **QQ Bot 已落地（通知 + 群指令；详见 `docs/qq-bot.md`）**：
  - `core/notify.py` — 通知抽象（定制转发 / 捞人 / 告警），管线只依赖协议，不 import QQ 细节
  - `qq/token.py` — AppAccessToken 缓存（提前刷新、并发只取一次、失败落审计、凭据不进日志）
  - `qq/client.py` — 群消息发送（5xx/429/网络错误重试 ≤3 次、401 换 token 后重试、4xx 不重试、超长截断、
    发送失败返回 `ok=False` 不抛异常，成功/重试/失败均落审计）
  - `qq/commands.py` + `qq/events.py` + `qq/dispatcher.py` — `pause/resume/status/help` 解析、
    白名单校验（非白名单忽略并告警）、事件幂等去重（256 条窗口）、走 `SessionMachine` 切换状态
  - `qq/notify.py` — 三条通知链路模板（定制订单含图片 URL；捞人含原因与 `resume` 指令；告警注明不自动处置）
  - `qq/runtime.py` — 配置装配：三项全空 = 关闭；半配置 = 启动失败；token/HTTP 客户端与 WS 网关共用
  - `qq/gateway.py` + `qq/ws_worker.py` + `qq/ingest.py` — **WebSocket 事件接入**（无公网时推荐）：
    Hello→Identify(`intents=1<<25`)→心跳(op=1/op=11)→READY；断线优先 `op=6 Resume`，
    `op=9`/4009 清 session，4006/4007/4008 作废 token 重连；webhook 与 WS 复用同一事件处理入口
  - `main.py` — `GET /api/qq/status`（含 `ws_enabled`）、`POST /api/qq/events`（webhook）、
    `/healthz.qq_configured`、`QQ_WS_ENABLED=true` 时启动/停止 WS worker
  - `pipeline.py` — 定制转发与捞人通知接入；`resume` 后把最近一条真人回复作为「口径基准」注入提示词
  - `tests/test_qq_*.py` + `tests/fakes.py` — 95 个离线用例（MockTransport + 本地 `websockets` 假网关 + 假客户端，不触网）
- **学习 / 每日总结已落地（详见 `docs/learning.md`）**：
  - `core/learning.py` — 学习流水协议（`JournalSink`）
  - `learning/store.py` — 本地文件存储（`profiles.json` / `playbook.json` / `journal/*.jsonl` / `summaries/*.md`，
    临时文件 + `os.replace` 原子写；数据只落 `service/data/learning/`）
  - `learning/recorder.py` — 互动流水 + 客户档案（写前脱敏手机号/邮箱/长数字）
  - `learning/playbook.py` — 话术库（入护栏过滤、去重、总量上限、按关键词注入提示词）
  - `learning/summarizer.py` + `learning/job.py` — 每日总结（LLM 严格 JSON、坏输出降级）与 `DAILY_SUMMARY_AT` 定时任务
  - `main.py` — 6 个 `/api/learning/*` 接口（档案列表/收货标记/删除、总结列表/立即总结、话术库）
- **桌面端依赖的后端接口（2026-12-04 补齐，见 `AGENTS.md` §11.5 / §13）**：
  - `session/store.py` + `session/machine.py` — `list_sessions()`（内存 / Redis 双实现；只读，不为未知 buyer 创建会话）
  - `core/audit.py` — `InMemoryAuditLog.read_all()`（与 `JsonlAuditLog` 同读取口径）
  - `main.py` — `GET /api/sessions?state=&limit=`（列表：状态过滤、更新时间倒序、最近一条摘要）与
    `GET /api/audit?limit=&event=&buyer_id=`（审计查询：时间倒序、事件/买家过滤）
  - `config.py` — 路径字段空值回退默认值（修复 `.env.example` 空 `REPLY_RULES_PATH=` / `AUDIT_LOG_PATH=` 导致的启动失败）
- `tests/` — 规则、护栏、LLM、状态机、管线、HTTP 启动校验、通道解析/映射、worker 隔离、钥匙串、Cookie 工具、
  供应商注册表/切换、QQ 全链路、学习模块、会话列表/审计接口

**验证（已实跑，不是推断）**：
- `uv run ruff check .` → All checks passed
- `uv run mypy .` → Success: no issues found in 53 source files
- `uv run pytest` → **465 passed, 1 skipped**（skip = 非 Windows 分支用例；含 QQ、learning 与接口用例）
- 真实入口冒烟（mock 后端）：`/healthz` 返回规则 sha 与 `xianyu_backend` → `/api/xianyu/status` 正常 →
  `POST /api/simulate/push` 入队后 **worker 真的走完整管线**；把 LLM 指向不可用端口时，
  观察到完整降级链：`message.recorded` → `session.pause(reason=llm_error…)` → `agent.escalated`
  （回复「稍等，我帮您确认一下」）→ 会话停在 `paused`，中文 UTF-8 审计正常
- 多供应商冒烟（真进程 + 两家假 key）：`healthz.llm_active=deepseek` → 入站消息时
  deepseek 401 **自动转到 qwen** 再 401 → 两家 `failures=1` 且 `last_error` 有值（无密钥泄漏）→
  整体降级为暂停 + 捞人话术 → `POST /api/llm/switch {qwen}` 生效（`healthz` 立即变 qwen）、
  未知名字返回 404；审计里同时有 `llm.failover` 与 `llm.switch`
- 桌面端接口冒烟（2026-12-04，隔离配置真进程 uvicorn）：`/api/sessions` 空列表 → `pause` 后出现
  `{"state":"paused","pause_reason":"http-check",...}` → `?state=auto` 为 0 条、`?state=bogus` → 422 →
  `/api/audit` 可按 `event=session.pause` 精确过滤且时间倒序；`/openapi.json` 200
- `.env` 空路径回归：修复前 `uv run uvicorn` 因 `REPLY_RULES_PATH=` 空值直接启动失败；修复后使用原样
  `.env`（含空路径键）可正常启动（回归用例 `tests/test_main.py::test_blank_path_env_falls_back_to_defaults`）

**未做（next）**：桌面端（P1 剩余，见 §8）；真实通道校准（`xianyu_login` / `xianyu_probe`，当前字段路径仍是依据库结构推断的假设）；
真实 LLM key 跑一次 `scripts/llm_check.py`；真实 QQ Bot 凭据验证取 token + WebSocket 收事件 + 群发送（清单见 `docs/qq-bot.md` §10）；
webhook 的 Ed25519 签名（仅当需要公网回调时，需先确认新增加密依赖）；`GET /api/alerts` 与商品/规则补齐接口（`AGENTS.md` §13.2 剩余）；
`service/monitor/`（异常识别、看板抓取，P2/P3）；生产 Redis（默认 `session_backend=memory`）；
`AUTO_REPLY_RATE_LIMIT_PER_MINUTE`（后端未实现，桌面端 UI 需标注「待实现」）。

## 7. 环境踩坑记录（可复用）

1. **`uv` 缓存必须重定向到仓库内**：默认缓存目录在 `AppData\Local\uv`，被文件沙箱拒绝（`拒绝访问 (os error 5)`）。已固定为：
   ```powershell
   $env:UV_CACHE_DIR='<repo>\.uv-cache'; $env:UV_PYTHON_INSTALL_DIR='<repo>\.uv-python'; $env:UV_LINK_MODE='copy'
   ```
2. **本机访问 GitHub 的 TLS/网络问题（2026-12-01 修正）**：早期观察到 Node 侧 `UNABLE_TO_VERIFY_LEAF_SIGNATURE`，曾判断为「TLS 中间人拦截」；实测**并非中间人**——git 用 OpenSSL 后端与 `github.com` 完成 TLS 1.3 握手，证书是 GitHub 真实证书（Sectigo 签发），系统根证书里也没有可疑 CA。真实情况是：
   - 沙箱内 git 默认的 **schannel 后端报 `SEC_E_NO_CREDENTIALS`**（拿不到 Windows 凭据/证书句柄），仓库本地加 `git config http.sslBackend openssl` 后握手与证书校验都正常；
   - **`github.com` 出口不稳定**：3 次 `git fetch` 成功 2 次（17.2s / 11.6s，失败 1 次 21.2s TCP 超时）；Node 探测 `github.com` 6 次成功 1 次、`api.github.com` 6 次成功 5 次（POST 可用）、`raw.githubusercontent.com` 会 `ECONNRESET`；
   - `pypi.org` 直连超时（原记录「pypi 直连正常」同样不成立，待复核）；`registry.npmjs.org` 直连正常。
   → 结论：Electron 二进制、Playwright 浏览器下载仍可能需要镜像或代理；git push 需要 GitHub 凭据，且要按次重试。
3. **系统只有 msys2 的 Python 3.14**，`uv` 不认（`Unknown operating system: mingw_x86_64_msvcrt_gnu`）；已用 `uv python install 3.11` 装受管解释器解决。
4. **依赖策略**：`pyxianyu` 作为可选 extra 隔离（`uv sync --extra xianyu`），默认不装——它是唯一可能频繁破坏兼容的依赖，且必须由 spike 先验证，不允许它污染核心链路。
5. **沙箱下 pytest 的坑（已内置规避）**：DSH Windows 沙箱里，用 POSIX mode `0o700` 创建的目录连创建者都读不了（`WinError 5`），而 pytest 的 `tmp_path`/`basetemp`/cache 全用 `0o700`。`service/tests/conftest.py` 已在测试进程内做了两件事：把 `os.mkdir(0o700)` 放宽为 `0o777`（Windows 上 mode 位除只读位外不参与 ACL，对普通开发机零影响），以及当系统 temp 根不可用时把 `tempfile.tempdir` 重定向到仓库内 `.pytest-tmproot/`。两者都不影响非沙箱环境。
6. **客户端编码**：用 PowerShell 的 `Invoke-RestMethod` 发中文 JSON 会因默认编码把中文变成 `??`（服务端本身 UTF-8 正常）；本地联调请用 Node `fetch` 或显式 UTF-8 字节体。

## 8. 下一步动作（建议顺序）

> 更新于 2026-12-04：P0 与 P1 后端（QQ Bot / 学习 / 桌面端依赖接口）已完成，剩余的是**桌面端**与**真实数据校验**。

1. **桌面端初始化（P1 剩余，当前可立即开工）**：
   - 建 `desktop/`：Electron + React 18 + TS strict + Vite + Tailwind + Zustand，主进程 / preload / 渲染进程三层隔离（`AGENTS.md` §11.1）；
   - 主进程先做：窗口、`safeStorage`、Python 子进程启动与 `/healthz` 探活、重启入口；
   - 页面顺序按 §11.5：先做**页面 2（会话监控，`GET /api/sessions` 已就绪）**与**页面 4（审计，`GET /api/audit` 已就绪）**，
     再做页面 1/5/6（分别依赖待补的登录、商品/规则接口）；
   - 提交前须过 `pnpm lint && pnpm tsc --noEmit && pnpm test`，UI 改动附手动验证路径。
2. **用真实账号校准通道（唯一没被真实数据验证过的一环，需维护者本机操作）**：
   - `cd service && uv sync --extra xianyu`
   - `uv run python scripts/xianyu_login.py`（把 Cookie 存进钥匙串）
   - `uv run python scripts/xianyu_probe.py --limit 3`（收 3 条真实推送，输出脱敏结构到 `service/data/xianyu-probe.json`）
   - 把 probe 结果交回：确认 `payload["1"]["2"]`=会话ID、`payload["1"]["10"]={senderUserId, reminderTitle, reminderContent}` 是否成立、
     平台是否下发稳定消息 ID（决定幂等）、会话所属商品 ID 在哪个字段（决定能否注入商品详情）
3. 按 2 的结论校准 `xianyu/pyxianyu_channel.py` 的 `decode_push()` / `map_item_payload()`，并把 `XIANYU_BACKEND=pyxianyu` 跑起来做真实收发；
   同时用真实 LLM key 跑 `scripts/llm_check.py`、用真实 QQ Bot 凭据验证取 token + WS 收事件 + 群发送。
4. **补齐剩余后端接口（`AGENTS.md` §13.2）**：`GET /api/alerts`（告警/捞人聚合，可先由 `/api/audit?event=` 派生）、
   `GET /api/items/{item_id}`、`POST /api/rules/reload`、`POST /api/xianyu/login` + 状态过期时间；
   Ed25519 签名仅当需要公网 webhook 时再做（需先确认新增加密依赖）。
5. **P2 经营侧能力**：`service/monitor/` 异常识别（退款不退货/虚假物流/辱骂骚扰/脱离平台）、议价频率告警、高频问题聚合；
   数据边界见 `AGENTS.md` §5.6（不得编造销售额/订单数/物流）。
6. 切生产存储：`SESSION_BACKEND=redis`（本地 Redis 联调）；P3 看板抓取（Playwright，`@experimental`，只读不驱动决策）。

> 已知风险提醒：pyxianyu 依赖社区逆向的私信协议，存在账号风控风险；**务必先用小号验证**，
> 并保持桌面端/接口的一键暂停可用。`pyxianyu` 是可选 extra，默认不安装。

