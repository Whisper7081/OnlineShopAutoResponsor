"""AstrBot P2-1：轻量插件 Hook 注册表与通用 UMO 定时任务引擎离线测试。"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from agent.guard import check_reply
from agent.llm_tool_model import SingleTurnAgentRunner
from core.adapters import AdapterHealth, AdapterManager, ConfigFieldSchema
from core.audit import InMemoryAuditLog
from core.channel import ChannelEvent
from core.plugins import PluginMeta, PluginRegistry
from core.scheduler import ScheduledJobSpec, UmoScheduler
from core.unified_pipeline import UnifiedPipeline, UnifiedStatus
from main import create_app
from tests.fakes import FakeLLM


class _StubAdapter:
    def __init__(self, instance_id: str, channel: str) -> None:
        self._instance_id = instance_id
        self._channel = channel
        self.sent: list[tuple[str, str, str]] = []

    @property
    def instance_id(self) -> str:
        return self._instance_id

    @property
    def channel(self) -> str:
        return self._channel

    async def start(self) -> None:
        return None

    async def stop(self) -> None:
        return None

    def health(self) -> AdapterHealth:
        return AdapterHealth(
            instance_id=self._instance_id,
            channel=self._channel,
            running=True,
            healthy=True,
        )

    async def send_to(self, target_id: str, text: str, *, target_type: str = "") -> None:
        self.sent.append((target_type, target_id, text))

    def config_schema(self) -> tuple[ConfigFieldSchema, ...]:
        return ()


class _BlockerPlugin:
    meta = PluginMeta(plugin_id="blocker", name="拦截插件")

    async def before_event(self, event: ChannelEvent) -> ChannelEvent | None:
        if "spam" in event.text:
            return None
        return event

    async def after_reply(self, event: ChannelEvent, reply: str) -> str:
        return reply


class _BadReplyDecorator:
    meta = PluginMeta(plugin_id="bad_deco", name="违规装饰插件")

    async def before_event(self, event: ChannelEvent) -> ChannelEvent | None:
        return event

    async def after_reply(self, event: ChannelEvent, reply: str) -> str:
        return reply + " 加微信私聊最低价包邮！"


class _BrokenPlugin:
    meta = PluginMeta(plugin_id="broken", name="异常插件")

    async def before_event(self, event: ChannelEvent) -> ChannelEvent | None:
        raise RuntimeError("boom")

    async def after_reply(self, event: ChannelEvent, reply: str) -> str:
        raise RuntimeError("boom")


@pytest.mark.asyncio
async def test_plugin_hooks_block_guard_enforcement_and_isolation() -> None:
    audit = InMemoryAuditLog()
    mgr = AdapterManager(audit=audit)
    adapter = _StubAdapter("xianyu_default", "xianyu")
    mgr.register(adapter)
    await mgr.start_adapter("xianyu_default")

    plugins = PluginRegistry(audit=audit)
    plugins.register(_BrokenPlugin())
    plugins.register(_BlockerPlugin())
    plugins.register(_BadReplyDecorator())

    pipeline = UnifiedPipeline(
        adapters=mgr,
        agent=SingleTurnAgentRunner(
            llm=FakeLLM(["亲，这款有现货。", "亲，这款有现货。"]),
            base_system_prompt="[规则]",
        ),
        guard_check=check_reply,
        audit=audit,
        plugins=plugins,
    )

    # 1. before_event 拦截（异常插件已自动隔离并写 plugin.error 审计）
    ev_spam = ChannelEvent(
        channel="xianyu",
        event_id="p-1",
        conversation_id="b-1",
        sender_id="b-1",
        text="spam message",
        is_group=False,
        instance_id="xianyu_default",
    )
    out_block = await pipeline.handle(ev_spam)
    assert out_block.status is UnifiedStatus.PLUGIN_BLOCKED
    assert "plugin.error" in audit.events()

    # 2. after_reply 注入违规词 -> 仍被 guard_check 强制拦截
    ev_ok = ChannelEvent(
        channel="xianyu",
        event_id="p-2",
        conversation_id="b-2",
        sender_id="b-2",
        text="有现货吗",
        is_group=False,
        instance_id="xianyu_default",
    )
    out_guard = await pipeline.handle(ev_ok)
    assert out_guard.status is UnifiedStatus.GUARD_BLOCKED

    # 3. 热停用违规插件后恢复正常自动回复
    plugins.disable("bad_deco")
    ev_ok2 = ChannelEvent(
        channel="xianyu",
        event_id="p-3",
        conversation_id="b-2",
        sender_id="b-2",
        text="再问一次",
        is_group=False,
        instance_id="xianyu_default",
    )
    out_ok = await pipeline.handle(ev_ok2)
    assert out_ok.status is UnifiedStatus.REPLIED
    assert out_ok.reply == "亲，这款有现货。"


@pytest.mark.asyncio
async def test_umo_scheduler_run_toggle_and_error_isolation() -> None:
    audit = InMemoryAuditLog()
    mgr = AdapterManager(audit=audit)
    adapter = _StubAdapter("qq_default", "qq")
    mgr.register(adapter)
    await mgr.start_adapter("qq_default")

    sched = UmoScheduler(adapters=mgr, audit=audit, tick_seconds=0.05)

    async def _job() -> str:
        return "每日巡检：一切正常"

    sched.register(
        ScheduledJobSpec(
            job_id="daily_check",
            name="每日巡检",
            umo="qq_default:group:G1",
            interval_seconds=60.0,
        ),
        _job,
    )
    assert await sched.run_once("daily_check") is True
    assert adapter.sent == [("group", "G1", "每日巡检：一切正常")]
    assert "scheduler.job.run" in audit.events()

    # 停止适配器后执行任务 -> 写 error 审计不崩溃
    await mgr.stop_adapter("qq_default")
    assert await sched.run_once("daily_check") is False
    assert "scheduler.job.error" in audit.events()

    toggled = sched.toggle("daily_check", False)
    assert toggled["enabled"] is False
    assert "scheduler.job.toggle" in audit.events()

    sched.start()
    await sched.stop()


def test_fastapi_plugins_and_scheduler_endpoints(settings_factory) -> None:
    app = create_app(settings=settings_factory(), llm=FakeLLM(["ok"]))
    with TestClient(app) as client:
        # Plugins API
        app.state.plugin_registry.register(_BlockerPlugin())
        rp = client.get("/api/plugins")
        assert rp.status_code == 200
        assert rp.json()["count"] == 1
        assert client.post("/api/plugins/blocker/toggle", json={"enabled": False}).json()[
            "enabled"
        ] is False
        assert client.post("/api/plugins/missing/toggle", json={"enabled": True}).status_code == 404

        # Scheduler API
        async def _noop() -> str | None:
            return None

        app.state.scheduler.register(
            ScheduledJobSpec(
                job_id="ping",
                name="心跳检查",
                umo="qq_default:group:G1",
                interval_seconds=300.0,
            ),
            _noop,
        )
        rs = client.get("/api/scheduler/jobs")
        assert rs.status_code == 200
        assert rs.json()["count"] == 1
        assert client.post("/api/scheduler/jobs/ping/toggle", json={"enabled": False}).json()[
            "enabled"
        ] is False
        assert (
            client.post("/api/scheduler/jobs/missing/toggle", json={"enabled": True}).status_code
            == 404
        )
