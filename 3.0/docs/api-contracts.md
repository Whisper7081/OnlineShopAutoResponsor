# API 契约

运行期契约以 FastAPI 应用实际暴露的 `/docs` 和 `/openapi.json` 为准。本页登记当前已实现的接口与规划接口；新增或变更接口时，先完成后端实现与测试，再更新本页，随后更新 `desktop/src/shared/` 类型及前端测试。

**鉴权约定**：除 `/healthz`、`/docs`、`/openapi.json`、`/redoc` 与平台带签名回调（`/api/qq/events`、`/api/wecom/events`）外，所有 `/api/*` 请求必须携带 `X-API-Token` 或 `Authorization: Bearer`，并满足本机 Host/Origin 约束；桌面端由主进程自动注入。详见[配置与密钥](configuration.md#本地-http-api-鉴权)。

## 已实现接口

| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/healthz` | 健康检查：规则 SHA、会话后端、通道、激活供应商、`qq_configured`、`wecom_configured`、`wechat_configured`、`learning_enabled` |
| GET | `/api/llm/providers` | 各供应商状态（active / failures / last_error） |
| POST | `/api/llm/switch` | 运行时切换供应商；未知名称返回 404 |
| GET | `/api/qq/status` | QQ 配置、白名单、WebSocket 状态（`ws_connected`、`last_ws_event_at`、`last_ws_error`） |
| POST | `/api/qq/events` | QQ webhook 事件入口；支持 op=13 Ed25519 回调校验与请求验签，验签失败返回 401 |
| GET | `/api/wecom/status` | 企业微信配置、白名单、长连接/回调与传输状态；不返回 Secret、Token、AES Key 或 webhook URL |
| GET | `/api/wechat/status` | 个人微信是否配置、发送白名单数量、本机客户端登录/就绪状态与脱敏错误；不返回 token、二维码或联系人标识 |
| GET | `/api/wecom/events` | 企业微信 URL 回调地址校验（Token 签名 + AES-256-CBC 解密 `echostr`）；未配置返回 409，验签/解密失败返回 401 |
| POST | `/api/wecom/events` | 企业微信 URL 回调事件入口（Token 签名 + AES-256-CBC 加解密），复用共享指令派发并返回加密 `stream` 回复 |
| GET | `/api/xianyu/status` | 闲鱼通道状态与登录态（`cookie_configured`、`unb_masked`、`auth_detail`、`saved_at`、`expires_at`、last_error、sync） |
| POST | `/api/xianyu/login` | 接收主进程扫码所得 Cookie：在线校验并保存校验中刷新后的凭据到系统钥匙串；真实通道会尝试重连，响应不含 Cookie |
| POST | /api/xianyu/sync-conversations | 无请求体；回填最近 20 个会话各最多 60 条消息，返回 count 与可选 failed；不触发自动回复 |
| POST | `/api/xianyu/logout` | 删除系统钥匙串中的闲鱼 Cookie 与登录态元数据；真实通道会断开连接 |
| GET | `/api/items` | 本地商品资料清单 |
| POST | /api/items/sync-all | 无请求体；拉取最多 5 页、100 件在售商品并补查详情，保留补充资料，返回 count 与可选 failed |
| GET | `/api/items/{item_id}` | 商品详情只读；404 表示通道拿不到，命中时自动登记本地商品资料 |
| POST | `/api/items/{item_id}/sync` | 从闲鱼通道拉取商品快照并更新本地资料，保留已有补充文字与图片 |
| GET / PUT | `/api/items/{item_id}/knowledge` | 读取或保存商品补充文字资料与防串货识别别名 |
| POST / GET / DELETE | `/api/items/{item_id}/images[/{image_id}]` | 上传商品图片与发送说明（base64）、预览、删除；Agent 命中说明后经发图端口发送 |
| POST | `/api/rules/reload` | 重新加载 `agent/reply-rules.md`，返回 `sha256` 与 `loaded_at` |
| POST | `/api/simulate/inbound` | 直接处理一条假消息；仅 `XIANYU_BACKEND=mock` 时可用 |
| POST | `/api/simulate/push` | 将假消息入队并走后台 worker；仅 mock 通道可用 |
| GET | `/api/sessions?state=&q=&limit=` | 会话列表；支持状态过滤、关键词搜索、总数与最近消息摘要 |
| GET | `/api/sessions/{buyer_id}` | 单会话详情：状态、暂停原因、昵称、关联商品、最近消息及 `rich_messages` |
| POST | `/api/sessions/{buyer_id}/pause` | 暂停自动回复；409 表示状态冲突 |
| POST | `/api/sessions/{buyer_id}/resume` | 恢复自动回复并返回最近历史；409 表示非 paused |
| GET | `/api/audit?limit=&event=&buyer_id=` | 审计查询，按时间倒序；`event` 精确匹配，`buyer_id` 匹配目标或操作者 |
| GET | `/api/alerts?limit=&kind=&include_system=` | 从审计派生捞人、定制、告警与系统记录；默认不含 system |
| GET | `/api/monitor/overview?days=` | 运营总览只读聚合：会话分布、今日/窗口趋势、护栏原因分布、QQ/企微/个人微信通道指标（`channels[].conflicts` 为共享会话锁拦截次数）、热门咨询商品与客户/话术汇总（不含闲鱼官方交易/物流数据） |
| GET | `/api/monitor/questions?days=&limit=&item_id=` | 从本地互动流水只读聚合高频问题，并检查规则或商品资料覆盖缺口 |
| GET | `/api/monitor/dashboard` | P3 看板只读抓取（experimental）；未启用或失败时返回 `ok=false` 与可读原因 |
| GET | `/api/learning/profiles?q=` | 客户档案列表，支持搜索及收货、可删除状态 |
| GET | `/api/learning/profiles/{buyer_id}/record` | 单个客户完整记录：档案、聊天记录、关联商品、订单与图片 |
| POST | `/api/learning/profiles/{buyer_id}/received` | 人工标记“已确认收货” |
| DELETE | `/api/learning/profiles/{buyer_id}` | 删除客户档案；只能由人工选择触发 |
| GET | `/api/learning/summaries` | 历史每日总结 |
| POST | `/api/learning/summarize` | 立即执行一次每日总结，供运维或联调使用；`day` 仅接受合法 `YYYY-MM-DD`，否则 422 |
| GET | `/api/learning/playbook` | 当前话术库 |

## 规划接口（未实现）

暂无（企业微信 URL 回调 `GET/POST /api/wecom/events` 已迁入上表）。

## 契约规则

- `/api/simulate/*` 仅用于开发联调，生产 UI 不得依赖。
- 个人微信入站在后端进程内完成（本地库轮询），没有 `/api/wechat/events`；登录态由用户自己的微信客户端管理，没有 `/api/wechat/logout`。
- 接口新增或变更必须：后端实现与 pytest → 更新本页 → 前端共享类型与 vitest。
- 错误响应协议：所有错误统一返回 `{"code": "<稳定错误码>", "detail": <可读说明或校验详情>}`（实现见 `service/api_errors.py`，桌面端 `ApiError.code`）。调用方按 `code` 做分支判断，`detail` 只面向人阅读、不参与业务判断，也不得透出凭据或内部堆栈；未显式指定错误码时按 HTTP 状态兜底映射。新增业务错误场景须在 `ErrorCode` 登记稳定码，并同步本页与桌面端文案映射。详见下文“错误码清单”。
- 前端类型与 `/docs` 不一致时，以运行中的接口文档为准并修正前端。
- 如引入 OpenAPI 类型生成等依赖，须先按仓库依赖规则取得维护者确认。
- 会话详情等接口的字段与错误语义以 `service/main.py` 及实际响应为准；本页是索引，不替代 OpenAPI。

## 闲鱼同步状态与错误

两项同步接口使用现有本地 API 鉴权。未登录、模拟模式或历史连接未就绪返回 409，平台/本地处理失败返回 502，总超时返回 504。部分成功仍返回 200，count 为已保存商品件数或新增消息数，failed 为单项失败数；已保存结果保留，重复点击共享当前任务。

GET /api/xianyu/status 的 sync 按 items、conversations 分别包含 state（waiting / running / ok / partial / error）、count、failed、detail、finished_at；last_error 为脱敏连接错误。登出或换号取消旧任务并清空进度。凭据保存成功不等于 WebSocket 已连接，以 connected 为准。

## 错误码清单

HTTP 状态码表达类别，`code` 表达具体原因；同一个状态码下可能对应多个 `code`。当前已登记的稳定错误码（`service/api_errors.py: ErrorCode`）：

| code | 典型 HTTP | 含义 |
|---|---|---|
| `bad_request` | 400 | 请求内容不合法 |
| `unauthorized` | 401 | 缺少或无效的本地 API 令牌 / 签名校验失败 |
| `forbidden` | 403 | 来源或操作不被允许 |
| `not_found` | 404 | 资源、供应商、补偿任务等不存在 |
| `method_not_allowed` | 405 | 方法不支持 |
| `conflict` | 409 | 通用状态冲突（兜底） |
| `validation_error` | 422 | 请求参数校验失败 |
| `rate_limited` | 429 | 触发限流 |
| `bad_gateway` | 502 | 上游/本地处理失败 |
| `service_unavailable` | 503 | 依赖模块未初始化或功能不可用 |
| `gateway_timeout` | 504 | 上游超时 |
| `request_failed` | 4xx | 未列出的 4xx 兜底 |
| `internal_error` | 5xx | 未列出的 5xx 兜底 |
| `session_state_conflict` | 409 | 会话状态不允许暂停/恢复 |
| `session_closed` | 409 | 会话已关闭 |
| `recovery_job_busy` | 409 | 补偿任务仍在执行 |
| `recovery_not_notice` | 409 | 仅允许补发未确认的运营通知 |
| `recovery_retry_exhausted` | 409 | 通知补偿次数已达上限 |
| `channel_not_configured` | 409 | 未登录或未切换到真实闲鱼通道 |
| `channel_not_connected` | 409 | 闲鱼连接尚未就绪 |
| `sync_timeout` | 504 | 同步超时，已保存记录保留 |
| `sync_failed` | 502 | 同步失败，检查登录态与网络 |
| `mock_only` | 409 | 仅模拟通道支持该操作 |
| `feature_disabled` | 503 | 功能未启用 |
| `provider_injected` | 409 | 使用注入的模型客户端，无法切换/测试供应商 |
| `config_invalid` | 409/422 | 配置内容不合法 |
| `login_invalid` | 422 | 登录数据格式无效 |

桌面端在 `desktop/src/renderer/api/errors.ts` 的 `CODE_MESSAGES` 中把上述 `code` 映射为用户可读文案；未登记的 `code` 回退到按状态码的通用文案。
