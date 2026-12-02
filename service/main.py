"""FastAPI 入口。

启动即校验，缺一即失败（不允许静默降级）：
- `agent/reply-rules.md` 必须存在且非空 → 否则抛 ReplyRulesError，服务起不来；
- LLM 配置必须齐全。

桌面端「暂停自动回复」开关与 QQ 群 `pause`/`resume` 指令共用
`/api/sessions/{buyer_id}/pause|resume`，状态切换一律走 SessionMachine（带审计）。
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import cast

from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, Field

from agent.chat import GroupChatResponder
from agent.context import ItemTracker, SessionContextProvider
from agent.intent import LLMIntentParser
from agent.llm import HttpLLMClient, LLMClient
from agent.providers import ProviderRegistry, ProviderSpec, load_provider_specs
from agent.rules import ReplyRules, load_reply_rules
from config import ConfigError, Settings, get_settings
from core.audit import AuditEntry, AuditSink, JsonlAuditLog
from pipeline import OutcomeStatus, SupportAgent
from qq.client import QQBotClient
from qq.events import VALIDATION_OP
from qq.gateway import QQGateway
from qq.ingest import handle_event
from qq.models import QQEventResponse, QQStatusView, QQWebhookEvent
from qq.runtime import QQRuntime, build_qq_runtime
from qq.ws_worker import QQWebSocketWorker
from session.machine import SessionMachine
from session.models import BuyerSession, SessionTransitionError
from session.store import InMemorySessionStore, RedisSessionStore, SessionStore
from worker import InboundWorker
from xianyu.credentials import default_secret_store
from xianyu.mock import MockXianyuChannel
from xianyu.protocol import InboundMessage, XianyuChannel

VIEW_MESSAGE_LIMIT = 10


# --------------------------------------------------------------------- 模型
class HealthResponse(BaseModel):
    status: str
    rules_sha256: str
    session_backend: str
    xianyu_backend: str
    llm_active: str
    qq_configured: bool


class ChannelStatus(BaseModel):
    backend: str
    connected: bool


class ProviderStatusView(BaseModel):
    name: str
    model: str
    active: bool
    failures: int
    last_error: str | None = None


class ProvidersResponse(BaseModel):
    active: str
    providers: list[ProviderStatusView] = Field(default_factory=list)


class SwitchRequest(BaseModel):
    name: str = Field(min_length=1)


class InboundRequest(BaseModel):
    msg_id: str = Field(min_length=1)
    buyer_id: str = Field(min_length=1)
    buyer_nick: str = ""
    text: str = ""
    item_id: str | None = None
    # 仅 mock 联调用：模拟买家发来的图片 URL（真实通道由适配层解析）
    image_urls: tuple[str, ...] = ()


class SimulateResponse(BaseModel):
    status: OutcomeStatus
    reply: str | None = None
    reason: str | None = None


class PauseRequest(BaseModel):
    actor: str = Field(default="desktop", min_length=1)
    reason: str = "manual"


class ResumeRequest(BaseModel):
    actor: str = Field(default="desktop", min_length=1)


class SessionView(BaseModel):
    buyer_id: str
    state: str
    pause_reason: str | None = None
    messages: list[str] = Field(default_factory=list)


class ResumeResponse(SessionView):
    history: list[str] = Field(default_factory=list)


def _view(session: BuyerSession) -> SessionView:
    return SessionView(
        buyer_id=session.buyer_id,
        state=session.state.value,
        pause_reason=session.pause_reason,
        messages=[f"{m.role.value}:{m.text}" for m in session.recent(VIEW_MESSAGE_LIMIT)],
    )


def _build_store(settings: Settings) -> SessionStore:
    if settings.session_backend == "redis":
        return RedisSessionStore(settings.redis_url)
    return InMemorySessionStore()


def _build_channel(settings: Settings) -> XianyuChannel:
    """按配置选择通道：mock（默认）或 pyxianyu 真实通道。"""
    if settings.xianyu_backend == "pyxianyu":
        from xianyu.pyxianyu_channel import PyxianyuChannel

        return PyxianyuChannel(secret_store=default_secret_store())
    return MockXianyuChannel()


def _default_llm_factory(settings: Settings) -> Callable[[ProviderSpec], LLMClient]:
    """按供应商配置造 HTTP 客户端；超时与厂商私有字段都从配置来。"""

    def build(spec: ProviderSpec) -> LLMClient:
        return HttpLLMClient(
            api_key=spec.api_key,
            base_url=spec.base_url,
            model=spec.model,
            timeout=settings.llm_timeout_seconds,
            extra_body=spec.extra_body,
        )

    return build


def _registry(request: Request) -> ProviderRegistry | None:
    return cast(ProviderRegistry | None, getattr(request.app.state, "llm_registry", None))


def _providers_view(registry: ProviderRegistry) -> ProvidersResponse:
    return ProvidersResponse(
        active=registry.active_name,
        providers=[
            ProviderStatusView(
                name=status.name,
                model=status.model,
                active=status.active,
                failures=status.failures,
                last_error=status.last_error,
            )
            for status in registry.status()
        ],
    )


# --------------------------------------------------------------------- 工厂
def create_app(
    *,
    settings: Settings | None = None,
    channel: XianyuChannel | None = None,
    store: SessionStore | None = None,
    llm: LLMClient | None = None,
    llm_factory: Callable[[ProviderSpec], LLMClient] | None = None,
    qq_client: QQBotClient | None = None,
) -> FastAPI:
    resolved = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        rules: ReplyRules = load_reply_rules(resolved.reply_rules_path)
        # 单供应商模式这里等价于 require_llm()；多供应商模式会校验每家的 key 是否就绪
        provider_specs = load_provider_specs(resolved)

        audit = JsonlAuditLog(resolved.audit_log_path)
        session_store = store if store is not None else _build_store(resolved)
        machine = SessionMachine(
            session_store, audit, history_limit=resolved.session_history_limit
        )
        # 闲鱼通道先建对象、后连接：QQ 的 /reply 需要它做真人代发
        chat_channel = channel if channel is not None else _build_channel(resolved)

        registry: ProviderRegistry | None = None
        llm_client: LLMClient
        if llm is not None:
            # 测试/定制注入的单一客户端：不参与供应商切换
            llm_client = llm
        else:
            registry = ProviderRegistry(
                provider_specs,
                factory=llm_factory or _default_llm_factory(resolved),
                audit=audit,
                active=resolved.llm_provider or None,
            )
            llm_client = registry

        # 自然语言指令解析器（仅 QQ_NL_ENABLED=true 时构造；只产出提议，不执行）
        intent_parser = LLMIntentParser(llm_client) if resolved.qq_nl_enabled else None
        # 群答疑的只读上下文（QQ_CHAT_CONTEXT_ENABLED=true 时启用；只读、脱敏）
        item_tracker = ItemTracker()
        context_provider = (
            SessionContextProvider(
                store=session_store,
                tracker=item_tracker,
                item_lookup=chat_channel.get_item_info,
            )
            if resolved.qq_chat_context_enabled
            else None
        )
        # 群内 LLM 问答（仅 QQ_CHAT_ENABLED=true 时构造；只回答，不碰买家会话）
        chat_responder = (
            GroupChatResponder(
                llm=llm_client,
                rules=rules,
                max_chars=resolved.qq_chat_max_chars,
                context_provider=context_provider,
            )
            if resolved.qq_chat_enabled
            else None
        )

        # QQ 是可选通知通道：三项全空则关闭；半配置在 build 内即抛 ConfigError。
        # 放在连通道之前，配置失败时不会留下未关闭的通道连接。
        qq_runtime = build_qq_runtime(
            resolved,
            machine=machine,
            audit=audit,
            client=qq_client,
            human_sender=chat_channel,
            intent_parser=intent_parser,
            chat_responder=chat_responder,
        )
        await chat_channel.connect()

        app.state.rules = rules
        app.state.machine = machine
        app.state.channel = chat_channel
        app.state.session_store = session_store
        app.state.llm_registry = registry
        app.state.audit = audit
        app.state.qq = qq_runtime
        app.state.agent = SupportAgent(
            settings=resolved,
            channel=chat_channel,
            store=session_store,
            machine=machine,
            rules=rules,
            llm=llm_client,
            audit=audit,
            notifier=qq_runtime.notifier if qq_runtime is not None else None,
            item_tracker=item_tracker,
        )
        # 入站消息流 -> 管线；worker 在后台常驻，单条失败不影响后续
        app.state.worker_task = InboundWorker(
            channel=chat_channel, agent=app.state.agent, audit=audit
        ).start()
        # WebSocket 事件接入（无公网回调地址时使用）；不开启则只用 webhook 路由
        qq_ws_task: asyncio.Task[None] | None = None
        qq_ws_worker: QQWebSocketWorker | None = None
        if resolved.qq_ws_enabled:
            if qq_runtime is None:
                raise ConfigError(
                    "QQ_WS_ENABLED=true 但 QQ Bot 未配置"
                    "（需要 QQ_BOT_APPID / QQ_BOT_SECRET / QQ_TARGET_GROUP_OPENID）"
                )
            qq_ws_worker = QQWebSocketWorker(
                gateway=QQGateway(
                    token_provider=qq_runtime.token_manager,
                    url=resolved.qq_ws_url,
                    intents=resolved.qq_ws_intents,
                    audit=audit,
                ),
                runtime=qq_runtime,
                audit=audit,
            )
            # 暴露连接状态给 /api/qq/status（只读观测字段）
            qq_runtime.gateway = qq_ws_worker.gateway
            qq_ws_task = qq_ws_worker.start()
        try:
            yield
        finally:
            worker_task = getattr(app.state, "worker_task", None)
            if isinstance(worker_task, asyncio.Task):
                await InboundWorker.stop(worker_task)
            await chat_channel.close()
            if qq_ws_worker is not None and qq_ws_task is not None:
                qq_ws_worker.stop()
                await QQWebSocketWorker.stop_task(qq_ws_task)
            if qq_runtime is not None:
                await qq_runtime.aclose()
            aclose = getattr(llm_client, "aclose", None)
            if callable(aclose):
                await aclose()

    app = FastAPI(title="xianyu-custom-agent", version="0.1.0", lifespan=lifespan)

    def _agent(request: Request) -> SupportAgent:
        return cast(SupportAgent, request.app.state.agent)

    def _machine(request: Request) -> SessionMachine:
        return cast(SessionMachine, request.app.state.machine)

    def _qq(request: Request) -> QQRuntime | None:
        return cast(QQRuntime | None, getattr(request.app.state, "qq", None))

    # ------------------------------------------------------------- 路由
    @app.get("/healthz")
    async def healthz(request: Request) -> HealthResponse:
        rules = cast(ReplyRules, request.app.state.rules)
        registry = _registry(request)
        return HealthResponse(
            status="ok",
            rules_sha256=rules.sha256,
            session_backend=resolved.session_backend,
            xianyu_backend=resolved.xianyu_backend,
            llm_active=registry.active_name if registry is not None else "injected",
            qq_configured=_qq(request) is not None,
        )

    @app.get("/api/llm/providers")
    async def list_llm_providers(request: Request) -> ProvidersResponse:
        registry = _registry(request)
        if registry is None:
            return ProvidersResponse(active="injected", providers=[])
        return _providers_view(registry)

    @app.post("/api/llm/switch")
    async def switch_llm_provider(request: Request, payload: SwitchRequest) -> ProvidersResponse:
        registry = _registry(request)
        if registry is None:
            raise HTTPException(status_code=409, detail="当前使用注入的 LLM 客户端，无法切换供应商")
        try:
            registry.activate(payload.name)
        except ConfigError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return _providers_view(registry)

    @app.get("/api/qq/status")
    async def qq_status(request: Request) -> QQStatusView:
        runtime = _qq(request)
        gateway = runtime.gateway if runtime is not None else None
        return QQStatusView(
            configured=runtime is not None,
            api_base=resolved.qq_api_base,
            group_configured=bool(resolved.qq_target_group_openid.strip()),
            admin_count=len(resolved.qq_admin_ids),
            commands_ready=runtime is not None and runtime.dispatcher.admin_count > 0,
            ws_enabled=resolved.qq_ws_enabled,
            ws_connected=bool(gateway is not None and gateway.connected),
            last_ws_event_at=gateway.last_event_at if gateway is not None else None,
            last_ws_error=gateway.last_error if gateway is not None else None,
        )

    @app.post("/api/qq/events")
    async def qq_events(request: Request, payload: QQWebhookEvent) -> QQEventResponse:
        """QQ 事件回调（webhook 接入方式）。

        不做签名校验（官方 Ed25519 验证需额外依赖，见 docs/qq-bot.md），
        因此只接受**配置的目标群**、且发送者必须在 QQ_ADMIN_USER_IDS 白名单内。
        没有公网回调地址时改用 `QQ_WS_ENABLED=true` 的 WebSocket 接入。
        """
        runtime = _qq(request)
        if runtime is None:
            raise HTTPException(
                status_code=409,
                detail="QQ Bot 未配置（QQ_BOT_APPID / QQ_BOT_SECRET / QQ_TARGET_GROUP_OPENID）",
            )

        audit = cast(AuditSink, request.app.state.audit)
        if payload.op == VALIDATION_OP:
            audit.write(
                AuditEntry(
                    event="qq.webhook.validation",
                    actor="qq",
                    summary="收到回调地址校验事件（op=13），当前未实现 Ed25519 签名",
                    result="unsupported",
                )
            )
            raise HTTPException(
                status_code=501,
                detail="回调地址校验需要 Ed25519 签名，当前版本未实现（见 docs/qq-bot.md）",
            )

        return await handle_event(runtime=runtime, audit=audit, payload=payload)

    @app.get("/api/xianyu/status")
    async def xianyu_status(request: Request) -> ChannelStatus:
        channel = request.app.state.channel
        return ChannelStatus(
            backend=resolved.xianyu_backend,
            connected=bool(getattr(channel, "connected", False)),
        )

    @app.post("/api/simulate/inbound")
    async def simulate_inbound(request: Request, payload: InboundRequest) -> SimulateResponse:
        """本地联调用：只有假通道才允许注入消息，真实通道必须由 WebSocket 驱动。"""
        if not isinstance(request.app.state.channel, MockXianyuChannel):
            raise HTTPException(status_code=409, detail="当前通道不是 mock，禁止注入消息")
        inbound = InboundMessage(
            msg_id=payload.msg_id,
            buyer_id=payload.buyer_id,
            buyer_nick=payload.buyer_nick,
            text=payload.text,
            item_id=payload.item_id,
            image_urls=payload.image_urls,
        )
        outcome = await _agent(request).handle(inbound)
        return SimulateResponse(status=outcome.status, reply=outcome.reply, reason=outcome.reason)

    @app.post("/api/simulate/push")
    async def simulate_push(request: Request, payload: InboundRequest) -> dict[str, str]:
        """把消息塞进通道队列，由后台 worker 走完整链路（异步，不返回处理结果）。"""
        channel_now = request.app.state.channel
        if not isinstance(channel_now, MockXianyuChannel):
            raise HTTPException(status_code=409, detail="当前通道不是 mock，禁止注入消息")
        channel_now.push_inbound(
            InboundMessage(
                msg_id=payload.msg_id,
                buyer_id=payload.buyer_id,
                buyer_nick=payload.buyer_nick,
                text=payload.text,
                item_id=payload.item_id,
                image_urls=payload.image_urls,
            )
        )
        return {"status": "accepted"}

    @app.get("/api/sessions/{buyer_id}")
    async def get_session(request: Request, buyer_id: str) -> SessionView:
        return _view(await _machine(request).get(buyer_id))

    @app.post("/api/sessions/{buyer_id}/pause")
    async def pause_session(
        request: Request, buyer_id: str, payload: PauseRequest
    ) -> SessionView:
        try:
            session = await _machine(request).pause(
                buyer_id, reason=payload.reason, actor=payload.actor
            )
        except SessionTransitionError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return _view(session)

    @app.post("/api/sessions/{buyer_id}/resume")
    async def resume_session(
        request: Request, buyer_id: str, payload: ResumeRequest
    ) -> ResumeResponse:
        try:
            session, history = await _machine(request).resume(buyer_id, actor=payload.actor)
        except SessionTransitionError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        view = _view(session)
        return ResumeResponse(
            buyer_id=view.buyer_id,
            state=view.state,
            pause_reason=view.pause_reason,
            messages=view.messages,
            history=[f"{m.role.value}:{m.text}" for m in history],
        )

    return app


app = create_app()
