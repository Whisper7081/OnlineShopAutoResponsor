"""运行配置。

所有密钥与外部参数一律走环境变量（或 .env，仅限非密钥项）；禁止硬编码。
Cookie / 闲鱼登录态不进本文件，只允许存系统钥匙串。
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, ValidationInfo, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

SERVICE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SERVICE_DIR.parent


class ConfigError(RuntimeError):
    """配缺失或非法时抛出；服务启动阶段必须显式失败，不允许降级启动。"""


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=SERVICE_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # ---- 本地 HTTP API 鉴权 ----
    # 桌面端主进程每次启动生成随机 token，经环境变量注入后端；独立运行后端时
    # 必须显式提供同一个 token，或显式关闭鉴权（仅限本机开发/测试）。
    local_api_auth_enabled: bool = True
    local_api_token: SecretStr = SecretStr("")
    local_api_allowed_hosts: str = "127.0.0.1,localhost,::1"

    # ---- LLM（OpenAI 兼容；支持多供应商 + 切换 + 故障转移） ----
    # 单供应商模式（llm_providers_json 为空时生效）
    llm_api_key: SecretStr = SecretStr("")
    llm_base_url: str = "https://api.deepseek.com/v1"
    llm_model: str = "deepseek-flash"
    # 厂商私有请求字段（JSON）；DeepSeek 默认开思考模式，客服场景关掉更省更快
    llm_extra_body: str = '{"thinking": {"type": "disabled"}}'
    llm_timeout_seconds: float = 30.0

    # 多供应商模式：JSON 数组，按 priority 升序依次尝试（数值小的先用）。
    # 每项形如 {"name","base_url","model","api_key_env","extra_body","priority","enabled"}；
    # 完整示例见 service/.env.example 与 docs/llm-providers.md。
    llm_providers_json: str = ""
    # 兼容别名：环境变量 LLM_PROVIDERS（更短、更好写）；两者都为空时走单供应商模式。
    # 同时配置时以 LLM_PROVIDERS_JSON 为准。
    llm_providers: str = ""
    # 激活的供应商名；留空 = 按 priority 顺序的第一个
    llm_provider: str = ""

    # ---- QQ 官方 Bot ----
    qq_bot_appid: str = ""
    qq_bot_secret: SecretStr = SecretStr("")
    qq_target_group_openid: str = ""
    qq_admin_user_ids: str = ""
    # 为 true（或 QQ_ADMIN_USER_IDS 含 *）时，群内任何人 @机器人 均可使用（仅建议内部群）
    qq_allow_all_group_members: bool = False
    # QQ 回调地址校验（op=13）的一次性本地令牌；未配置时拒绝 op=13，避免任意
    # 调用方把服务当作 Ed25519 签名预言机。QQ 回调 URL 可携带
    # `?validation_token=...`，或通过请求头 X-Xianyu-Validation-Token 传入。
    qq_validation_token: SecretStr = SecretStr("")
    # QQ 事件签名时间戳允许的最大偏差（秒）；超过即拒绝，防重放。
    qq_webhook_max_skew_seconds: float = 300.0
    # 发消息的 API 域名（注意与取 token 的 bots.qq.com 不同）
    qq_api_base: str = "https://api.sgroup.qq.com"
    # 取 AppAccessToken 的地址
    qq_token_url: str = "https://bots.qq.com/app/getAppAccessToken"
    # token 提前刷新的安全余量（秒），避免临界过期
    qq_token_refresh_margin_seconds: float = 60.0
    # 群消息发送最多尝试次数；硬性上限 3（见 AGENTS.md §5.7）
    qq_max_send_attempts: int = 3
    qq_send_timeout_seconds: float = 10.0
    # 单条群通知的最大字符数，超长截断（QQ 群消息有长度上限）
    qq_notify_text_limit: int = 800
    # 事件接入方式：webhook 路由（POST /api/qq/events）始终可用；
    # WebSocket 需要后端主动连官方网关，适合没有公网回调地址的本地部署。
    qq_ws_enabled: bool = False
    qq_ws_url: str = "wss://api.sgroup.qq.com/websocket"
    # 订阅的事件 intent：群聊@机器人/单聊 = 1<<25；频道消息 = 1<<30（可按位叠加）
    qq_ws_intents: int = 1 << 25
    # 自然语言指令：白名单成员 @机器人 说人话 → LLM 解析成提议 → 群里回 yes 才执行。
    # 默认关闭：开启会把白名单成员的 @ 消息交给 LLM 解析（有 token 成本）。
    qq_nl_enabled: bool = True
    # 自然语言提议的确认有效期（秒）；过期作废，必须重新发起
    qq_nl_confirm_ttl_seconds: float = 120.0
    # 群内 LLM 问答（可选）：白名单成员 @机器人 提问 → 后端调 LLM 回答到群里。
    # 只回答、不写买家会话历史；默认关闭（每问一次消耗一次 LLM token）。
    qq_chat_enabled: bool = False
    qq_chat_max_chars: int = 300
    # 单个人两次提问的最小间隔（秒）与单群每分钟上限，防刷 token
    qq_chat_min_interval_seconds: float = 5.0
    qq_chat_group_per_minute: int = 20
    # 群答疑是否附带买家会话上下文（只读、脱敏：状态/最近消息/真人口径/商品标题）。
    # 仅当问句里能识别出 buyer_id 时才加载；默认关闭。
    qq_chat_context_enabled: bool = False

    # ---- 企业微信智能机器人（官方 API 模式） ----
    wecom_bot_id: str = ""
    wecom_bot_secret: SecretStr = SecretStr("")
    wecom_target_chat_id: str = ""
    wecom_admin_user_ids: str = ""
    wecom_allow_all_group_members: bool = False
    wecom_webhook_url: SecretStr = SecretStr("")
    wecom_callback_token: SecretStr = SecretStr("")
    wecom_callback_encoding_aes_key: SecretStr = SecretStr("")
    wecom_callback_receive_id: str = ""
    wecom_ws_enabled: bool = True
    wecom_ws_url: str = "wss://openws.work.weixin.qq.com"
    wecom_ws_heartbeat_seconds: float = 30.0
    wecom_max_send_attempts: int = 3
    wecom_send_timeout_seconds: float = 10.0
    wecom_notify_text_limit: int = 4000
    wecom_notify_transport: Literal["auto", "webhook", "bot"] = "auto"
    wecom_nl_enabled: bool = True
    wecom_nl_confirm_ttl_seconds: float = 120.0
    wecom_chat_enabled: bool = False
    wecom_chat_max_chars: int = 300
    wecom_chat_min_interval_seconds: float = 5.0
    wecom_chat_group_per_minute: int = 20
    wecom_chat_context_enabled: bool = False

    # ---- 个人微信号 / 个人微信群（本机 4.x 客户端，见 docs/wechat-pc-integration-design.md）----
    # 空 = 关闭；配置后向这些会话发送通知 / 接收指令
    wechat_notify_targets: str = ""
    wechat_notify_text_limit: int = 2000
    # PC 模式：发送后是否用数据库回读校验（wechatauto verify）
    wechat_pc_verify: bool = True
    # PC 模式发送风控（见 docs/wechat-pc-risk-control.md）
    # 以下三项是“跑飞熔断阈值”，不是平台配额：正常使用永远碰不到
    wechat_pc_min_interval_seconds: float = 10.0
    wechat_pc_max_per_minute: int = 10
    wechat_pc_max_per_day: int = 200
    wechat_pc_dedupe_seconds: float = 600.0
    wechat_pc_quiet_hours: str = "23:00-08:00"
    wechat_pc_breaker_failures: int = 3
    wechat_pc_breaker_cooldown_seconds: float = 900.0
    # PC 模式拟人化节奏（随机延迟、活跃时段、按字数模拟输入耗时）
    wechat_pc_human_pacing: bool = True
    wechat_pc_base_delay_seconds: float = 8.0
    wechat_pc_per_char_seconds: float = 0.5
    wechat_pc_max_delay_seconds: float = 90.0
    wechat_pc_jitter_ratio: float = 0.3
    wechat_pc_long_pause_probability: float = 0.15
    wechat_pc_long_pause_seconds: float = 45.0
    wechat_pc_active_hours: str = "09:00-12:00,13:30-18:00,19:30-22:00"
    wechat_pc_skip_probability: float = 0.0
    # PC 入站轮询间隔（秒）
    wechat_pc_inbound_interval_seconds: float = 1.0
    wechat_admin_user_ids: str = ""
    wechat_allow_all_members: bool = False
    # 个人微信群里的自然语言指令（@机器人 说人话，LLM 识别意图）
    wechat_nl_enabled: bool = True
    wechat_nl_confirm_ttl_seconds: float = 120.0

    # 回复汇报聚合窗口（秒）；0 = 逐条汇报，不合并
    reply_report_window_seconds: float = 60.0

    # ---- 闲鱼通道 ----
    # mock: 假通道（默认，开发/测试用）；pyxianyu: 真实通道（需先跑 scripts/xianyu_login.py）
    xianyu_backend: Literal["mock", "pyxianyu"] = "mock"

    # ---- 会话状态 ----
    redis_url: str = "redis://localhost:6379/0"
    # 生产用 redis；本地开发/测试用 memory，避免强依赖 Redis 才能起服务
    session_backend: Literal["memory", "sqlite", "redis"] = "sqlite"
    session_history_limit: int = 10

    # ---- 本地路径 ----
    reply_rules_path: Path = PROJECT_ROOT / "agent" / "reply-rules.md"
    audit_log_path: Path = SERVICE_DIR / "data" / "audit.jsonl"
    trace_log_path: Path = SERVICE_DIR / "data" / "traces.jsonl"
    items_data_dir: Path = SERVICE_DIR / "data" / "items"

    # ---- 学习 / 每日总结 ----
    # 每日总结 + 话术学习 + 客户档案；数据只落本地（service/data/learning/，不进仓库）
    learning_enabled: bool = True
    learning_data_dir: Path = SERVICE_DIR / "data" / "learning"
    # 每日总结触发时间（本地时间 HH:MM）
    daily_summary_at: str = "23:30"
    # 话术库上限与注入提示词的字数上限
    playbook_max_entries: int = 60
    playbook_inject_chars: int = 700

    # ---- 回复护栏 ----
    max_reply_chars: int = 200
    # 自动回复频率上限（条/分钟）；0 = 不限制。超过上限时跳过自动回复并写审计，
    # 会话保持 auto（窗口滚动后恢复）；不改变会话状态。
    auto_reply_rate_limit_per_minute: int = 0

    # ---- 受控 Tool-Calling Agent（AstrBot 演进开关） ----
    # 默认关闭，保持既有单轮生成链路；开启后由 ControlledToolAgent + 6 个白名单工具驱动
    agent_tool_calling_enabled: bool = False
    agent_tool_max_steps: int = 4
    agent_turn_timeout_seconds: float = Field(default=120.0, gt=0, le=600)
    agent_tool_timeout_seconds: float = Field(default=15.0, gt=0, le=120)
    agent_tool_max_calls: int = Field(default=12, ge=1, le=64)
    agent_tool_max_calls_per_step: int = Field(default=4, ge=1, le=16)
    inbound_concurrency: int = Field(default=4, ge=1, le=32)
    inbound_queue_capacity: int = Field(default=128, ge=1, le=4096)
    # 受控 MCP Server 列表（JSON 数组）；留空表示关闭
    mcp_servers_json: str = ""
    # 按 UMO 前缀绑定的场景人设列表（JSON 数组）；留空使用内置默认人设
    agent_personas_json: str = ""
    # 可选 Embedding 服务（留空时 RAG 使用零依赖纯中文 BM25）
    embedding_api_key: SecretStr = SecretStr("")
    embedding_base_url: str = ""
    embedding_model: str = ""

    # ---- 拟人化节奏 ----
    # 发送前按字符数模拟“打字时间”，避免秒回被识别为机器人；关闭即不等待。
    humanlike_typing_enabled: bool = True
    humanlike_ms_per_char: int = 40
    humanlike_min_delay_ms: int = 400
    humanlike_max_delay_ms: int = 4000
    # 拟人分段发送（开启后按换行拆分为最多 3 段依次发出）
    humanlike_split_reply_enabled: bool = False
    # 视觉理解灰度开关（开启后纯图片入站交由 VLM/Agent 看图决策，不再一刀切走定制固定话术）
    vision_understanding_enabled: bool = False

    # ---- 闲鱼登录态 ----
    # 仅用于按保存时间估算「预计过期时间」，不是平台权威值；0 = 不估算。
    xianyu_cookie_ttl_hours: float = 24.0

    # ---- 看板抓取（P3，@experimental，只读，独立进程）----
    dashboard_enabled: bool = False
    # 鱼小铺/卖家看板页面地址；留空表示未配置
    dashboard_url: str = ""
    dashboard_timeout_seconds: float = 45.0
    dashboard_headless: bool = True

    @field_validator(
        "reply_rules_path",
        "audit_log_path",
        "trace_log_path",
        "learning_data_dir",
        "items_data_dir",
        mode="before",
    )
    @classmethod
    def _blank_path_uses_default(cls, value: object, info: ValidationInfo) -> object:
        """`.env.example` 里留空的路径键按「未配置」处理，回退到字段默认值.

        回归：`REPLY_RULES_PATH=` / `AUDIT_LOG_PATH=` 的空串会变成 `Path(".")`，
        按 README 快速开始（`cp .env.example .env`）跑服务会因读不到规则文件而启动失败。
        只对这三个路径字段做回退，避免改变空字符串在其他配置项上的语义。
        """
        if isinstance(value, str) and not value.strip() and info.field_name:
            return cls.model_fields[info.field_name].default
        return value

    @property
    def qq_admin_ids(self) -> frozenset[str]:
        """管理员 QQ 白名单，逗号分隔，自动去空。"""
        return frozenset(part.strip() for part in self.qq_admin_user_ids.split(",") if part.strip())

    def require_llm(self) -> None:
        """单供应商模式的启动校验；多供应商模式由 agent.providers 校验。"""
        if not self.llm_api_key.get_secret_value():
            raise ConfigError("缺少 LLM_API_KEY，无法启动客服 Agent")
        if not self.llm_base_url.strip():
            raise ConfigError("缺少 LLM_BASE_URL")
        if not self.llm_model.strip():
            raise ConfigError("缺少 LLM_MODEL")

    @property
    def wecom_admin_ids(self) -> frozenset[str]:
        return frozenset(
            part.strip() for part in self.wecom_admin_user_ids.split(",") if part.strip()
        )

    @property
    def wecom_bot_configured(self) -> bool:
        return bool(
            self.wecom_bot_id.strip()
            or self.wecom_bot_secret.get_secret_value().strip()
            or self.wecom_target_chat_id.strip()
        )

    @property
    def wecom_callback_configured(self) -> bool:
        return bool(
            self.wecom_callback_token.get_secret_value().strip()
            and self.wecom_callback_encoding_aes_key.get_secret_value().strip()
        )

    @property
    def wecom_callback_any_configured(self) -> bool:
        return bool(
            self.wecom_callback_token.get_secret_value().strip()
            or self.wecom_callback_encoding_aes_key.get_secret_value().strip()
        )

    @property
    def wecom_configured(self) -> bool:
        return (
            self.wecom_bot_configured
            or self.wecom_callback_any_configured
            or bool(self.wecom_webhook_url.get_secret_value().strip())
        )

    def require_wecom(self) -> None:
        missing = [
            name
            for name, value in (
                ("WECOM_BOT_ID", self.wecom_bot_id.strip()),
                ("WECOM_BOT_SECRET", self.wecom_bot_secret.get_secret_value().strip()),
                ("WECOM_TARGET_CHAT_ID", self.wecom_target_chat_id.strip()),
            )
            if not value
        ]
        ws_bot_any = bool(
            self.wecom_bot_id.strip() or self.wecom_bot_secret.get_secret_value().strip()
        )
        if ws_bot_any and missing:
            raise ConfigError("企业微信智能机器人配置不完整，缺少: " + ", ".join(missing))
        if (
            self.wecom_target_chat_id.strip()
            and not ws_bot_any
            and not self.wecom_callback_any_configured
        ):
            raise ConfigError("企业微信智能机器人配置不完整，缺少: " + ", ".join(missing))
        if self.wecom_callback_any_configured:
            cb_missing = [
                name
                for name, value in (
                    ("WECOM_CALLBACK_TOKEN", self.wecom_callback_token.get_secret_value().strip()),
                    (
                        "WECOM_CALLBACK_ENCODING_AES_KEY",
                        self.wecom_callback_encoding_aes_key.get_secret_value().strip(),
                    ),
                )
                if not value
            ]
            if cb_missing:
                raise ConfigError("企业微信 URL 回调配置不完整，缺少: " + ", ".join(cb_missing))
            from wecom.crypto import decode_encoding_aes_key

            try:
                decode_encoding_aes_key(self.wecom_callback_encoding_aes_key.get_secret_value())
            except ValueError as exc:
                raise ConfigError(str(exc)) from exc
            if not self.wecom_target_chat_id.strip():
                raise ConfigError("企业微信 URL 回调模式缺少: WECOM_TARGET_CHAT_ID")
        if (
            self.wecom_bot_configured
            and not self.wecom_ws_enabled
            and not self.wecom_callback_configured
        ):
            raise ConfigError("企业微信 URL 回调模式未配置；请启用 WECOM_WS_ENABLED 或配置回调凭据")

    @property
    def wechat_configured(self) -> bool:
        return bool(self.wechat_notify_targets.strip())

    def require_wechat(self) -> None:
        """个人微信配置校验：全空关闭；只配管理员不配目标视为半配置。"""
        if not (
            self.wechat_notify_targets.strip()
            or self.wechat_admin_user_ids.strip()
            or self.wechat_allow_all_members
        ):
            return
        if not self.wechat_notify_targets.strip():
            raise ConfigError("个人微信配置不完整，缺少: WECHAT_NOTIFY_TARGETS")

    @property
    def wechat_admin_ids(self) -> frozenset[str]:
        return frozenset(
            part.strip() for part in self.wechat_admin_user_ids.split(",") if part.strip()
        )

    def require_qq(self) -> None:
        """QQ Bot 启动校验：三项必须齐全，半配置一律启动失败，不做静默降级。"""
        missing = [
            name
            for name, value in (
                ("QQ_BOT_APPID", self.qq_bot_appid.strip()),
                ("QQ_BOT_SECRET", self.qq_bot_secret.get_secret_value().strip()),
                ("QQ_TARGET_GROUP_OPENID", self.qq_target_group_openid.strip()),
            )
            if not value
        ]
        if missing:
            raise ConfigError("QQ Bot 配置不完整，缺少: " + ", ".join(missing))


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
