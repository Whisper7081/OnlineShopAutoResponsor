# 多供应商 LLM 接入、切换与自检

> 目标：**支持多个 API、互相调换、运行中可切换**。一条命令看清每个 key 通不通、快不快；
> 单次请求内自动故障转移，切换供应商不影响正在处理的请求。
>
> 相关实现：`service/agent/providers.py`（供应商注册表 + 故障转移）、
> `service/agent/llm.py`（OpenAI 兼容 HTTP 客户端）、`service/main.py`（`/api/llm/*` 接口）、
> `service/scripts/llm_check.py`（连通性自检脚本）。

## 1. 为什么要多供应商

- **限流与可用性**：单家返回 429 限流、5xx 故障或区域网络抖动时，自动换下一家，客服对话不中断。
- **成本优化**：日常走低价档模型，故障转移链把贵的旗舰模型排在后面兜底；哪家降价换哪家。
- **合规与地域**：按业务所在地/客户所在地选择可用的厂商与模型。
- **可替换**：所有厂商都走 OpenAI 兼容的 `POST {base_url}/chat/completions`，换厂商只改配置，不改代码。

## 2. 配置（两种模式，二选一）

配置写在 `service/.env`（已被 `.gitignore` 忽略，不入库）。**.env 改完必须重启服务才生效。**
`.env.example` 只给了单供应商最小项；多供应商配置照本文抄进 `service/.env`。

### 2.1 只用一个供应商（最小配置）

```dotenv
LLM_API_KEY=sk-xxxx
LLM_BASE_URL=https://api.deepseek.com/v1
LLM_MODEL=deepseek-chat
```

- 该供应商在系统内部的固定名字是 `default`（`/api/llm/providers` 里看到的就是它）。
- 可选补充：
  - `LLM_TIMEOUT_SECONDS=30`（默认 30 秒）
  - `LLM_EXTRA_BODY={"thinking":{"type":"disabled"}}`（默认值就是它，DeepSeek 客服场景建议保留；换到别家模型时置为 `{}`，见 §5）

### 2.2 主 DeepSeek + 备 Qwen + 第三 GLM（多供应商）

```dotenv
# 每家的 key 用不同环境变量名，避免互相覆盖
DEEPSEEK_API_KEY=sk-xxxx
DASHSCOPE_API_KEY=sk-xxxx
ZHIPU_API_KEY=sk-xxxx

# 供应商列表：JSON 数组，按 priority 升序依次尝试（数值小的先用）
LLM_PROVIDERS_JSON=[{"name":"deepseek","base_url":"https://api.deepseek.com/v1","model":"deepseek-chat","api_key_env":"DEEPSEEK_API_KEY","extra_body":{"thinking":{"type":"disabled"}},"priority":10},{"name":"qwen","base_url":"https://dashscope.aliyuncs.com/compatible-mode/v1","model":"qwen-plus","api_key_env":"DASHSCOPE_API_KEY","priority":20},{"name":"glm","base_url":"https://open.bigmodel.cn/api/paas/v4","model":"glm-4-flash","api_key_env":"ZHIPU_API_KEY","priority":30}]

# 启动时激活哪家；留空 = priority 最小的那家（这里是 deepseek）
LLM_PROVIDER=
```

> 环境变量名是 **`LLM_PROVIDERS_JSON`**（对应 `Settings.llm_providers_json`）。
> 也兼容更短的 **`LLM_PROVIDERS`**（两者都填时以 `LLM_PROVIDERS_JSON` 为准）。
> 注意别写成别的拼写（例如 `LLM_PROVIDER_JSON` 少个 S）：那样会被静默忽略、退回单供应商模式，
> 启动时报"缺少 LLM_API_KEY"——这是最容易踩的坑。

`LLM_PROVIDERS_JSON` 每一项的字段：

| 字段 | 必填 | 说明 |
|------|------|------|
| `name` | 是 | 供应商名，用于切换与状态展示；不可重复 |
| `base_url` | 是 | OpenAI 兼容根地址，客户端会拼 `/chat/completions` |
| `model` | 是 | 模型名，以厂商控制台当前为准 |
| `api_key_env` | 否 | 指向保存 key 的环境变量名，如 `DEEPSEEK_API_KEY`；为空时回退 `LLM_API_KEY` |
| `extra_body` | 否 | 该厂商私有请求字段（JSON 对象），默认 `{}` |
| `priority` | 否 | 整数，默认 `100`；数值越小越优先 |
| `enabled` | 否 | `false` 时整项跳过（不加载） |

行为要点：

- 某家 `api_key_env` 指向的环境变量为空、且 `LLM_API_KEY` 也为空 → **跳过这一家**并打一行 warning
  （只记录供应商名与变量名，绝不记录 key）；只要还有一家可用，服务照常启动。
- 所有供应商都不可用 / JSON 非法 / 缺必填字段 → **启动失败**（`ProviderConfigError` / `ConfigError`），
  不静默降级。
- 多供应商模式下 `LLM_BASE_URL`、`LLM_MODEL` 不再参与选择；`LLM_API_KEY` 只作缺省回退
  （某一项没写 `api_key_env`、或对应环境变量为空时才会用到它）。
- JSON 里**不要内联 key 明文**，只写 `api_key_env` 让 key 留在环境变量里。

## 3. 切换与故障转移语义

### 3.1 启动时激活

- 按 `LLM_PROVIDER` 激活对应供应商；
- `LLM_PROVIDER` 留空或未设置 = 激活 `priority` 最小的那家；
- 指定了不存在的名字 → **启动失败**并报错，不会静默回落到第一家。

### 3.2 单次请求内自动故障转移

每次调用 LLM 时按下面的顺序尝试，**成功即返回**：

1. 当前激活的供应商；
2. 其余供应商按 `priority` 升序。

失败处理：

- 记录该家的 `failures += 1` 与 `last_error`（单行错误摘要，截断后 ≤200 字符，不含 key）；
- 写一条审计 `llm.failover`（summary 形如 `deepseek -> qwen`）；
- 继续尝试下一家，全部失败才抛 `LLMError`。

两条重要事实：

- **故障转移不会改变"激活供应商"**：本次请求成功后，下一次请求仍然从激活项开始尝试。
- 全部供应商都失败时，该条买家消息不会丢：客服管线捕获 `LLMError` 后**转人工接管**
  （暂停该会话自动回复 + 发送固定话术，审计 `agent.escalated`，原因 `llm_error:...`）。

### 3.3 运行时切换（HTTP 接口）

服务默认跑在 `http://127.0.0.1:10086`。Windows PowerShell 里 `curl` 是 `Invoke-WebRequest` 的别名，
请用 `curl.exe`：

```powershell
# 查看全部供应商状态（active / failures / last_error）
curl.exe http://127.0.0.1:10086/api/llm/providers

# 切换到 qwen；下一次请求开始生效
curl.exe -X POST http://127.0.0.1:10086/api/llm/switch `
  -H "Content-Type: application/json" -d "{\"name\":\"qwen\"}"
```

返回结构（两个接口一致）：

```json
{
  "active": "qwen",
  "providers": [
    {"name": "deepseek", "model": "deepseek-chat", "active": false, "failures": 1, "last_error": "LLMError: LLM 请求失败: HTTP 401"},
    {"name": "qwen", "model": "qwen-plus", "active": true, "failures": 0, "last_error": null}
  ]
}
```

语义细节：

- **下一次请求才生效**：切换只改内存里的"激活项"，正在处理中的请求不受影响；
- 未知名字 → HTTP `404`，`detail` 说明是哪个供应商不认识；
- 切换本身**不验证新供应商是否真能连通**——想确认真能通，先跑 `scripts/llm_check.py`（§6）；
- 运行期切换**不持久化**：重启后回到 `LLM_PROVIDER` 配置的激活项；
  `failures` / `last_error` 也是进程内计数，重启清零；
- `GET /healthz` 的 `llm_active` 字段也能看到当前激活名。

### 3.4 审计

所有切换与故障转移都落审计日志（默认 `service/data/audit.jsonl`，`AUDIT_LOG_PATH` 可改）：

| 事件 | actor | 触发 | extra |
|------|-------|------|-------|
| `llm.switch` | `api` | `POST /api/llm/switch` 成功 | `{"from": 旧, "to": 新}` |
| `llm.failover` | `llm` | 某家失败且还有下一家可试 | `{"from": ..., "to": ..., "error": 摘要}`，`result="failed"` |

错误摘要经过单行压缩与截断，**审计里不会出现 api key**。

## 4. 各厂商对照表（OpenAI 兼容）

| 厂商 | base_url | 常用模型名（示例） | 备注 |
|------|----------|--------------------|------|
| DeepSeek | `https://api.deepseek.com/v1` | `deepseek-chat`、`deepseek-reasoner` | 默认开思考模式；客服场景建议 `extra_body={"thinking":{"type":"disabled"}}` |
| 阿里通义（DashScope compatible-mode） | `https://dashscope.aliyuncs.com/compatible-mode/v1` | `qwen-plus`、`qwen-turbo`、`qwen-max`、`qwen-flash` | 模型需在控制台开通；国际站为 `https://dashscope-intl.aliyuncs.com/compatible-mode/v1` |
| 智谱 GLM | `https://open.bigmodel.cn/api/paas/v4` | `glm-4-flash`、`glm-4-plus`、`glm-4.6` | base_url 自带 `/v4` 段，别再加 `/v1` |
| 月之暗面 Kimi | `https://api.moonshot.cn/v1` | `moonshot-v1-8k`、`moonshot-v1-32k`、`moonshot-v1-128k`、`kimi-latest` | 长上下文模型单价更高，客服场景 8k 足够 |
| 火山方舟（豆包） | `https://ark.cn-beijing.volces.com/api/v3` | 推理接入点 ID（`ep-...`）或 `doubao-...` 系列模型 ID | 需先在方舟控制台开通模型/创建接入点；`model` 填接入点 ID 最稳 |

> **以上模型名只是示例，一律以各家控制台当前展示为准，厂商会更新模型列表。**
> 表格里的 base_url 于 **2026-11-30** 在本机用假 key 逐个实测：不带有效 key 请求
> `/chat/completions` 均返回 **HTTP 401**（鉴权失败），说明域名、TLS 与接口路径都可达；
> 未做"有效 key 成功调用"的实测（本机没有可用 key）。国际站方面，`dashscope-intl`
> 同样返回 401 可达；火山方舟国际站（`ark.ap-southeast.bytepluses.com`）本机 TLS 握手失败，
> 因此**未列入上表**，需要国际站请自行验证后再写进配置。

### 4.1 桌面端自动获取供应商模型

在桌面端「系统设置 → LLM 配置 → 可视化供应商」中新增或编辑供应商后，可点击模型字段旁的
**“获取模型”**按钮，让应用向该供应商的 OpenAI 兼容 `GET {base_url}/models` 接口查询可用模型：

- **`api_key_env` 是环境变量名，不是密钥本身**：例如填写 `DEEPSEEK_API_KEY`（大写字母、数字、
  下划线），真正的 `sk-...` API Key 填在卡片下方“独立 API Key”密码框中。新增供应商会自动
  带出 `PROVIDER_N_API_KEY` 变量名，可直接使用或按需修改；
- 优先使用该卡片当前填写的 API Key（草稿）；草稿为空时使用已保存到 `safeStorage` 的对应
  `api_key_env` 密钥，未配置时回退单供应商 `LLM_API_KEY`；
- 请求由 Electron 主进程发出，API Key 只在主进程内存与请求头中使用，不返回渲染层、
  不写入日志或明文配置；错误提示不回显密钥或原始响应；
- 返回的模型名会在模型字段下方列出，选择后自动回填 `model`；如果服务不支持 `/models`
  （如返回 404）或鉴权失败，页面会给出提示，仍可手动填写模型名称；
- 获取模型列表不会自动保存配置。选择好模型后仍需点击“保存配置”或“保存并重启后端”，
  后端重启后新模型配置才会生效。

## 5. `extra_body`：厂商私有字段

不同厂商在标准字段之外各有私有请求字段，放在 `extra_body` 里随请求体一起发送：

- **只补充、不覆盖**：客户端先填 `model` / `messages` / `temperature`，`extra_body` 用
  `setdefault` 方式补充，不会改掉核心字段；
- **DeepSeek 默认开思考模式**：客服回复很短（≤200 字），思考模式只会拉高延迟和 token 消耗，
  建议显式关闭 `{"thinking": {"type": "disabled"}}`；
- **切到其它厂商时不要带这个字段**：部分厂商不认识 `thinking`，会直接返回 400。
  多供应商模式里 `extra_body` 是**每项独立**的（默认 `{}`），所以只给 DeepSeek 项写；
  单供应商模式换厂商时，把 `LLM_EXTRA_BODY` 改成 `{}` 或换成该厂商自己的字段；
- 私有字段属于各厂商协议细节，换模型/厂商升级时可能变化，以厂商文档为准。

## 6. 连通性自检：`scripts/llm_check.py`

用途：**一条命令看清每个 key 通不通、快不快**。它读取当前 `.env` 解析出的供应商列表，
对每家发一次极小的真实请求，输出状态、延迟与错误摘要。

```powershell
cd service

# 测全部供应商（多供应商模式全部、单供应商模式只有 default）
uv run python scripts/llm_check.py

# 只测某一家（不存在则报错退出 2）
uv run python scripts/llm_check.py --provider qwen

# 单家超时（秒，默认 15）
uv run python scripts/llm_check.py --timeout 8

# 机器可读，便于接监控
uv run python scripts/llm_check.py --json
```

人类可读输出示例（延迟为实测毫秒；key 只显示"已配置"）：

```text
供应商      模型            状态    延迟      备注
----------  --------------  ------  --------  ----------------------------------
deepseek    deepseek-chat   可用    812ms     key 已配置；回复: OK
qwen        qwen-plus       失败    -         鉴权失败（key 无效或无权限）
glm         glm-4-flash     可用    1193ms    key 已配置；回复: OK
```

- 每家的请求：`system="你是连通性探针"`，`user="回复 OK 两个字符即可"`，只发一次；
- 记录字段：是否可用、耗时 ms、返回内容前 20 字（压缩空白）、失败摘要（≤120 字）；
- **任何输出都不打印 api key**（连前几位也不打印）；
- 逐家测完立即 `aclose()` 释放连接；
- 退出码：`0` 全部可用；`1` 有失败；`2` 参数或配置错误（如没有配置任何可用供应商）。
- `--json` 每项字段：`name`、`model`、`ok`、`latency_ms`、`reply_preview`、`error`。

推荐用法：**改完 `.env`、切换供应商前后、每天开工前各跑一次**；也可以挂到启动脚本里。

## 7. 成本与延迟

客服场景的消息特征（与本项目实现一致）：

- 回复很短（护栏上限 200 字）；
- 每次请求的输入 = 固定 system prompt（`agent/reply-rules.md` 约 1500 字 + 边界声明）
  + 商品详情（几百字）+ 最近 10 条历史（几百字）；
- 输出 ≤200 字。

粗算方法（不写具体单价，单价以各家官网价目为准）：

```text
日成本 ≈ Σ 每条消息输入 token × 输入单价
       + 输入中命中缓存的前缀 token × 缓存命中单价
       + 每条消息输出 token × 输出单价
```

按"一天 500 条消息"估：

- 输入约 2000~3000 汉字/条 ≈ 2000~6000 token/条 → 一天 **1M~3M token**；
- 输出约 200~300 token/条 → 一天 **0.1M~0.2M token**。

结论：**量级很小**——按低价档模型（`deepseek-chat`、`qwen-plus` 一类）的公开价目估算，
一天 500 条约在每天几元人民币以内，相对人工客服成本可忽略；换成旗舰模型会贵一个数量级左右，
所以"日常用便宜档、贵的排后面兜底"是合理的 `priority` 排法。**具体金额以官网价目为准**。

省钱的杠杆（比换便宜模型更稳）：

1. **固定前缀命中上下文缓存**：把稳定不变的 system prompt 放最前面（实现已如此），
   商品详情和历史放后面。DeepSeek 的缓存命中价远低于未命中价，所以
   **"回复规则文件稳定、不频繁改动"本身就省钱**；反之每次改 prompt 前段都会让缓存失效。
2. **关掉思考模式**（DeepSeek `extra_body`，见 §5）：短回复不需要推理链，省 token 也省延迟。
3. **历史只带最近 10 条**（`SESSION_HISTORY_LIMIT`）：更早的历史对客服回复贡献很小。

延迟方面：客服场景感知的主要是首 token 延迟。自检脚本的 `latency_ms` 可以直接对比各家的快慢，
把快且稳的一家放在 `priority` 前面。

## 8. 排障

先跑自检：

```powershell
cd service
uv run python scripts/llm_check.py
```

脚本会对失败做归类提示（401/403 → "鉴权失败（key 无效或无权限）"；超时 → "超时"；其它 → 原始摘要），
按下面顺序排查：

| 现象 | 常见原因 | 处理 |
|------|----------|------|
| `鉴权失败（key 无效或无权限）` / HTTP 401、403 | key 写错/已吊销/没有该模型权限；或环境变量没加载 | 对照厂商控制台重建 key；确认 `.env` 在 `service/.env`（不是仓库根），改完重启；确认 `api_key_env` 名字拼对 |
| `超时` | 网络/代理抖动、厂商首包慢、超时设太短 | `--timeout 30` 再试；检查 `HTTPS_PROXY`；换一家验证是不是单家故障 |
| HTTP 404 / "model not found" | `base_url` 路径写错（漏 `/v1`、多写 `/v1`）或模型名不存在 | 对照 §4；模型名以控制台当前为准 |
| HTTP 400 "unknown field" / 字段不被支持 | `extra_body` 带了该厂商不认识的字段（典型：把 DeepSeek 的 `thinking` 带给了别家） | 把该供应商的 `extra_body` 改为 `{}` 或换成厂商支持的字段 |
| 启动报"没有可用的 LLM 供应商" | `LLM_PROVIDERS_JSON` 写了，但各家 `api_key_env` 都为空 | 至少给一家填 key；再跑自检 |
| 启动报"缺少 LLM_API_KEY" | 单供应商模式没配 key；或多供应商 JSON 变量名拼错、被忽略后退回单供应商模式 | 环境变量用 `LLM_PROVIDERS_JSON` 或 `LLM_PROVIDERS`（其它拼写不认） |
| 切换后行为没变 | 运行时切换下一次请求才生效 | 看 `GET /api/llm/providers` 的 `active`；必要时重启确认配置 |
| `POST /api/llm/switch` 返回 404 | 供应商名字拼错 | 对照 `GET /api/llm/providers` 返回的 `name` |

补充：

- `.env` 里 JSON 写成一行最稳（长行没问题），不要带注释符号 `#`；
- 服务日志里只出现供应商名与错误摘要，不会出现 key。

## 9. 安全

- **key 只放环境变量 / `.env`**：`.env` 已在 `.gitignore` 里（不入库），不要贴进聊天、工单、截图。
  代码里禁止硬编码 key，文档与示例一律用假值 `sk-xxxx`。
- **每家一个环境变量名**：`DEEPSEEK_API_KEY`、`DASHSCOPE_API_KEY`、`ZHIPU_API_KEY`……
  轮换某一家只改对应变量后重启，不影响其它家。
- **日志与审计永不打印 key**：故障转移摘要只保留"类型 + 错误信息"并截断；自检脚本只输出
  "key 已配置"。
- **`LLM_PROVIDERS_JSON` 只写 `api_key_env`**，不要把 key 明文内联进 JSON（整段配置可能被备份、
  日志、聊天记录带出去）。
- **key 泄漏处置**：立刻到厂商控制台吊销并重建 key → 更新 `.env` → 重启服务 →
  再跑一次 `scripts/llm_check.py` 确认可用。
