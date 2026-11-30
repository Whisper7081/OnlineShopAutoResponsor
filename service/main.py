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

from agent.llm import HttpLLMClient, LLMClient
from agent.providers import ProviderRegistry, ProviderSpec, load_provider_specs
from agent.rules import ReplyRules, load_reply_rules
from config import ConfigError, Settings, get_settings
from core.audit import JsonlAuditLog
from pipeline import OutcomeStatus, SupportAgent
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
        chat_channel = channel if channel is not None else _build_channel(resolved)
        await chat_channel.connect()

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

        app.state.rules = rules
        app.state.machine = machine
        app.state.channel = chat_channel
        app.state.session_store = session_store
        app.state.llm_registry = registry
        app.state.agent = SupportAgent(
            settings=resolved,
            channel=chat_channel,
            store=session_store,
            machine=machine,
            rules=rules,
            llm=llm_client,
            audit=audit,
        )
        # 入站消息流 -> 管线；worker 在后台常驻，单条失败不影响后续
        app.state.worker_task = InboundWorker(
            channel=chat_channel, agent=app.state.agent, audit=audit
        ).start()
        try:
            yield
        finally:
            worker_task = getattr(app.state, "worker_task", None)
            if isinstance(worker_task, asyncio.Task):
                await InboundWorker.stop(worker_task)
            await chat_channel.close()
            aclose = getattr(llm_client, "aclose", None)
            if callable(aclose):
                await aclose()

    app = FastAPI(title="xianyu-custom-agent", version="0.1.0", lifespan=lifespan)

    def _agent(request: Request) -> SupportAgent:
        return cast(SupportAgent, request.app.state.agent)

    def _machine(request: Request) -> SessionMachine:
        return cast(SessionMachine, request.app.state.machine)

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
