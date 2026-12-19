# API 契约

运行期契约以 FastAPI 应用实际暴露的 `/docs` 和 `/openapi.json` 为准。本页登记当前已实现的接口与规划接口；新增或变更接口时，先完成后端实现与测试，再更新本页，随后更新 `desktop/src/shared/` 类型及前端测试。

## 已实现接口

| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/healthz` | 健康检查：规则 SHA、会话后端、通道、激活供应商、`qq_configured`、`wecom_configured`、`wechat_configured`、`learning_enabled` |
| GET | `/api/llm/providers` | 各供应商状态（active / failures / last_error） |
| POST | `/api/llm/switch` | 运行时切换供应商；未知名称返回 404 |
| GET | `/api/qq/status` | QQ 配置、白名单、WebSocket 状态（`ws_connected`、`last_ws_event_at`、`last_ws_error`） |
| POST | `/api/qq/events` | QQ webhook 事件入口；支持 op=13 Ed25519 回调校验与请求验签，验签失败返回 401 |
| GET | `/api/wecom/status` | 企业微信配置、白名单、长连接/回调与传输状态；不返回 Secret、Token、AES Key 或 webhook URL |
| GET | `/api/wechat/status` | 个人微信桥接是否配置、发送白名单数量、桥接登录态/就绪状态与最近错误；不返回 token、二维码或联系人标识 |
| POST | `/api/wechat/events` | 个人微信桥接转发入站文本消息；要求桥接 Bearer 口令，仅允许已配置个人微信会话，交给共享指令派发器并返回 `reply` |
| POST | `/api/wechat/logout` | 退出个人微信桥接当前登录态并写审计；未配置返回 409，桥接调用失败返回 502 |
| GET | `/api/wecom/events` | 企业微信 URL 回调地址校验（Token 签名 + AES-256-CBC 解密 `echostr`）；未配置返回 409，验签/解密失败返回 401 |
| POST | `/api/wecom/events` | 企业微信 URL 回调事件入口（Token 签名 + AES-256-CBC 加解密），复用共享指令派发并返回加密 `stream` 回复 |
| GET | `/api/xianyu/status` | 闲鱼通道状态与登录态（`cookie_configured`、`unb_masked`、`auth_detail`、`saved_at`、`expires_at`） |
| POST | `/api/xianyu/login` | 提交浏览器 Cookie：校验并调用真实通道验证后写入系统钥匙串；真实通道会尝试重连 |
| POST | `/api/xianyu/logout` | 删除系统钥匙串中的闲鱼 Cookie 与登录态元数据；真实通道会断开连接 |
| GET | `/api/items` | 本地商品资料清单 |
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
| POST | `/api/learning/summarize` | 立即执行一次每日总结，供运维或联调使用 |
| GET | `/api/learning/playbook` | 当前话术库 |

## 规划接口（未实现）

暂无（企业微信 URL 回调 `GET/POST /api/wecom/events` 已迁入上表）。

## 契约规则

- `/api/simulate/*` 仅用于开发联调，生产 UI 不得依赖。
- 桌面端个人微信扫码入口不是 HTTP 接口：它使用受限 preload IPC `wechat:open-login`，需要有效设置会话 token；主进程仅打开本机 loopback 桥接地址的 `/login` 页面，二维码和桥接口令不经过渲染进程或 IPC 返回值。
- 桌面端托管的个人微信桥接进程使用受限 preload IPC `wechat:bridge-status` / `wechat:bridge-start` / `wechat:bridge-stop`（均需设置会话 token）；仅启动配置的 `127.0.0.1:<显式端口>` 本机 HTTP 桥接，状态不包含口令或二维码。
- 接口新增或变更必须：后端实现与 pytest → 更新本页 → 前端共享类型与 vitest。
- 错误码约定：409 状态冲突，404 未知资源或供应商，401/403 用于鉴权；前端在统一映射层转换为用户可读文案。
- 前端类型与 `/docs` 不一致时，以运行中的接口文档为准并修正前端。
- 如引入 OpenAPI 类型生成等依赖，须先按仓库依赖规则取得维护者确认。
- 会话详情等接口的字段与错误语义以 `service/main.py` 及实际响应为准；本页是索引，不替代 OpenAPI。
