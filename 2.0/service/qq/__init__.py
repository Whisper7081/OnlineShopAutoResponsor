"""QQ 官方 Bot 封装（只走官方 API，不使用任何第三方逆向协议）。

模块划分：
- `models`      — 外部 JSON 的 Pydantic 结构与内部结果对象；
- `token`       — AppAccessToken 缓存（提前刷新、并发只刷新一次、凭据不进日志）；
- `client`      — 群消息发送（失败重试 ≤3 次、失败落审计、绝不抛异常打断主链路）；
- `commands`    — 群指令解析（pause / resume / status / help）；
- `events`      — webhook 报文 → 指令事件；
- `dispatcher`  — 白名单 + 幂等去重 + 调用会话状态机，返回群回复文本；
- `notify`      — 三条通知链路（捞人报告 / 定制订单转发 / 异常告警）；
- `runtime`     — 按配置装配成可注入的 `QQRuntime`。

依赖方向（AGENTS.md §6）：本包**不得** import `service/agent/`；
通知协议放在 `core/notify.py`，避免管线与 QQ 实现互相耦合。
"""
