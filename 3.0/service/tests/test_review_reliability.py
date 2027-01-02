"""审查修复：真实暂停竞态、持久化恢复、断线补偿、原子写盘和审计。"""
from __future__ import annotations

import asyncio
import json
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from agent.llm import LLMError
from agent.rules import load_reply_rules
from core.audit import AuditEntry, JsonlAuditLog
from core.recovery import RecoveryStore
from items_kb import ItemKnowledgeStore
from main import create_app
from pipeline import OutcomeStatus, SupportAgent
from session.machine import SessionMachine
from session.models import SessionState
from session.store import SQLiteSessionStore
from tests.fakes import FakeLLM
from xianyu.protocol import InboundMessage


def incoming(msg_id: str = "review-message", buyer_id: str = "review-buyer") -> InboundMessage:
    return InboundMessage(msg_id=msg_id, buyer_id=buyer_id, buyer_nick="review", text="你好")


def make_agent(settings_factory, channel, store, machine, audit, llm, **kwargs):
    settings = settings_factory()
    return SupportAgent(
        settings=settings, channel=channel, store=store, machine=machine, audit=audit,
        llm=llm, rules=load_reply_rules(settings.reply_rules_path), **kwargs,
    )


@pytest.mark.parametrize("response", [LLMError("synthetic"), "保证明天发货"])
async def test_manual_pause_wins_over_error_and_guard(
    settings_factory, channel, store, machine, audit, response
):
    started, finish = asyncio.Event(), asyncio.Event()

    class WaitingLLM:
        async def complete(self, **kwargs):
            started.set()
            await finish.wait()
            if isinstance(response, Exception):
                raise response
            return response

    agent = make_agent(settings_factory, channel, store, machine, audit, WaitingLLM())
    task = asyncio.create_task(agent.handle(incoming()))
    await started.wait()
    async with machine.buyer_lock("review-buyer"):
        await machine.pause("review-buyer", actor="desktop", reason="manual")
    finish.set()
    assert (await task).status is OutcomeStatus.PAUSED_SKIPPED
    assert channel.sent_texts == []
    assert (await machine.get("review-buyer")).paused_by == "desktop"


async def test_pause_resume_invalidates_old_generation(
    settings_factory, channel, store, machine, audit
):
    started, finish = asyncio.Event(), asyncio.Event()

    class WaitingLLM:
        async def complete(self, **kwargs):
            started.set()
            await finish.wait()
            return "旧回复"

    agent = make_agent(settings_factory, channel, store, machine, audit, WaitingLLM())
    task = asyncio.create_task(agent.handle(incoming()))
    await started.wait()
    async with machine.buyer_lock("review-buyer"):
        await machine.pause("review-buyer", actor="desktop", reason="manual")
        await machine.resume("review-buyer", actor="desktop")
    finish.set()
    await task
    assert channel.sent_texts == []


async def test_fallback_disconnect_still_notifies(settings_factory, channel, store, machine, audit):
    channel.send_reply = AsyncMock(side_effect=ConnectionError("synthetic"))
    notifier = AsyncMock()
    notifier.send_escalation.return_value = True
    agent = make_agent(settings_factory, channel, store, machine, audit,
                       FakeLLM([LLMError("synthetic")]), notifier=notifier)
    outcome = await agent.handle(incoming())
    assert outcome.status is OutcomeStatus.ESCALATED
    assert outcome.reply is None
    notifier.send_escalation.assert_awaited_once()
    assert (await machine.get("review-buyer")).state is SessionState.PAUSED


async def test_manual_pause_wins_over_tool_escalation(
    settings_factory, channel, store, machine, audit
):
    """F01：工具要求转人工前，人工已先暂停；不得覆盖接管人，也不得发送兜底。"""
    from agent.tooling import ControlledToolAgent, FunctionTool, ModelStepDecision
    from core.agent import ToolAccess, ToolCall, ToolResult, ToolSpec

    started, finish = asyncio.Event(), asyncio.Event()

    async def _takeover(_args, _umo, _buyer):
        started.set()
        await finish.wait()
        return ToolResult(ok=True, output="已转人工", summary="已请求人工")

    tool = FunctionTool(
        ToolSpec(name="request_human_takeover", description="转人工", access=ToolAccess.WRITE),
        _takeover,
    )

    class _Model:
        async def next_step(self, **kwargs):
            return ModelStepDecision(
                tool_call=ToolCall(name="request_human_takeover", arguments={"reason": "需要"})
            )

    tool_agent = ControlledToolAgent(
        model=_Model(), base_system_prompt="[规则]", tools=(tool,), audit=audit, max_steps=2
    )
    agent = make_agent(
        settings_factory, channel, store, machine, audit, FakeLLM([]), tool_agent=tool_agent
    )
    task = asyncio.create_task(agent.handle(incoming("tool-pause-message")))
    await started.wait()
    async with machine.buyer_lock("review-buyer"):
        await machine.pause("review-buyer", actor="desktop", reason="manual")
    finish.set()
    outcome = await task
    assert outcome.status is OutcomeStatus.PAUSED_SKIPPED
    assert channel.sent_texts == []
    session = await machine.get("review-buyer")
    assert session.paused_by == "desktop"
    assert session.pause_reason == "manual"


async def test_partial_split_delivery_does_not_resend_confirmed_chunks(
    tmp_path, settings_factory, channel, store, machine, audit
):
    """F04：分段部分成功后断线，已确认段落不重发；重启后不自动补发。"""
    recovery = RecoveryStore(tmp_path / "recovery.sqlite3")
    sent: list[str] = []

    async def send_reply(inbound, text):
        sent.append(text)
        if len(sent) == 2:
            raise ConnectionError("synthetic")
        return f"remote-{len(sent)}"

    channel.send_reply = AsyncMock(side_effect=send_reply)
    notifier = AsyncMock()
    notifier.send_escalation.return_value = True
    settings = settings_factory(humanlike_split_reply_enabled=True)
    agent = SupportAgent(
        settings=settings,
        channel=channel,
        store=store,
        machine=machine,
        audit=audit,
        llm=FakeLLM(["第一段\n第二段\n第三段"]),
        rules=load_reply_rules(settings.reply_rules_path),
        notifier=notifier,
        recovery=recovery,
    )
    outcome = await agent.handle(incoming("split-message"))
    assert outcome.status is OutcomeStatus.DELIVERY_PENDING
    assert sent == ["第一段", "第二段"]

    # 相同消息再次到达不会重发任何已确认或未知段落。
    again = await agent.handle(incoming("split-message"))
    assert again.status is OutcomeStatus.DELIVERY_PENDING
    assert sent == ["第一段", "第二段"]

    jobs = await recovery.list(unresolved=False)
    text_jobs = {job["part"]: job["state"] for job in jobs if job["kind"] == "text"}
    assert text_jobs["0"] == "confirmed"
    assert text_jobs["1"] == "unknown"

    await recovery.aclose()
    reopened = RecoveryStore(tmp_path / "recovery.sqlite3")
    assert any(
        job["kind"] == "text" and job["part"] == "1" and job["state"] == "unknown"
        for job in await reopened.list()
    )
    await reopened.aclose()


async def test_unknown_send_is_persisted_and_never_blindly_retried(
    tmp_path, settings_factory, channel, store, machine, audit
):
    recovery = RecoveryStore(tmp_path / "recovery.sqlite3")
    channel.send_reply = AsyncMock(side_effect=ConnectionError("synthetic"))
    notifier = AsyncMock()
    notifier.send_escalation.return_value = True
    agent = make_agent(settings_factory, channel, store, machine, audit, FakeLLM(["您好"]),
                       notifier=notifier, recovery=recovery)
    assert (await agent.handle(incoming())).status is OutcomeStatus.DELIVERY_PENDING
    assert (await agent.handle(incoming())).status is OutcomeStatus.DELIVERY_PENDING
    channel.send_reply.assert_awaited_once()
    await recovery.aclose()
    reopened = RecoveryStore(tmp_path / "recovery.sqlite3")
    jobs = await reopened.list()
    assert {j["kind"] for j in jobs} == {"turn", "text"}
    assert all(j["state"] == "unknown" for j in jobs)
    await reopened.aclose()


async def test_notification_false_retries_are_bounded(
    settings_factory, channel, store, machine, audit
):
    notifier = AsyncMock()
    notifier.send_escalation.return_value = False
    recovery = RecoveryStore()
    agent = make_agent(settings_factory, channel, store, machine, audit,
                       FakeLLM([LLMError("synthetic")]), notifier=notifier, recovery=recovery)
    await agent.handle(incoming())
    for _ in range(5):
        await agent.retry_notifications()
    assert notifier.send_escalation.await_count == 3
    assert next(j for j in await recovery.list() if j["kind"] == "notice")["attempts"] == 3
    assert "notify.pending" in audit.events()


async def test_sqlite_restart_preserves_control_and_deduplication(tmp_path, audit):
    path = tmp_path / "sessions.sqlite3"
    machine = SessionMachine(SQLiteSessionStore(path), audit)
    await machine.record_inbound(incoming())
    await machine.pause("review-buyer", actor="desktop", reason="manual")
    reopened = SessionMachine(SQLiteSessionStore(path), audit)
    session = await reopened.get("review-buyer")
    assert session.state is SessionState.PAUSED
    assert session.has_inbound_id("review-message")
    assert session.control_version == 1


def test_audit_corruption_incremental_index_and_privacy(tmp_path):
    audit = JsonlAuditLog(tmp_path / "audit.jsonl")
    audit.write(AuditEntry(event="message.recorded", actor="review", summary="买家原话"))
    audit.write(AuditEntry(event="review", actor="review", summary="地址：合成地址",
                           extra={"last_human_reply": "合成人工口径",
                                  "nested": {"authorization": "synthetic-private"}}))
    with audit.path.open("a", encoding="utf-8") as file:
        file.write("{broken}\n{partial")
    assert len(audit.read_all()) == 2
    assert audit.invalid_lines == 2
    assert "买家原话" not in audit.path.read_text(encoding="utf-8")
    assert "合成人工口径" not in audit.path.read_text(encoding="utf-8")
    assert "synthetic-private" not in audit.path.read_text(encoding="utf-8")
    with audit.path.open("a", encoding="utf-8") as file:
        file.write("}\n")
    audit.write(AuditEntry(event="review", actor="review"))
    count, entries = audit.query(event="review", limit=1, descending=True)
    assert count == 2 and len(entries) == 1
    assert len(audit.read_all()) == 3


def test_item_metadata_failure_keeps_complete_old_version(tmp_path, monkeypatch):
    import core.atomic

    store = ItemKnowledgeStore(tmp_path / "items")
    store.save_knowledge("review-item", notes="旧资料", aliases=["旧别名"])
    original = store.get_item("review-item")
    monkeypatch.setattr(core.atomic.os, "replace", lambda *args: (_ for _ in ()).throw(OSError()))
    with pytest.raises(OSError):
        store.save_knowledge("review-item", notes="新资料", aliases=["新别名"])
    assert store.get_item("review-item") == original


def test_item_image_add_and_delete_interrupt_keeps_consistent_references(tmp_path, monkeypatch):
    """F08：图片元数据写入失败时回滚新文件；删除时元数据失败保留原引用。"""
    import items_kb

    store = ItemKnowledgeStore(tmp_path / "items")
    store.save_knowledge("review-item", notes="旧资料", aliases=[])
    original = store.get_item("review-item")

    # 新增图片：图片文件写入成功但 meta 写入失败，不应留下无引用文件或坏元数据。
    real_atomic = items_kb.atomic_write

    def fail_meta(path, data):
        if path.name == "meta.json":
            raise OSError("synthetic meta failure")
        return real_atomic(path, data)

    monkeypatch.setattr(items_kb, "atomic_write", fail_meta)
    with pytest.raises(OSError):
        store.add_image("review-item", data=b"png", mime_type="image/png", send_note="说明")
    assert store.get_item("review-item") == original
    images_dir = tmp_path / "items" / "review-item" / "images"
    assert not images_dir.exists() or list(images_dir.iterdir()) == []

    # 删除图片：元数据写入失败时不能提前删除文件，引用仍完整可读。
    monkeypatch.setattr(items_kb, "atomic_write", real_atomic)
    image = store.add_image(
        "review-item", data=b"png", mime_type="image/png", send_note="说明"
    )
    before_delete = store.get_item("review-item")
    monkeypatch.setattr(items_kb, "atomic_write", fail_meta)
    with pytest.raises(OSError):
        store.delete_image("review-item", image.image_id)
    assert store.get_item("review-item") == before_delete
    assert store.get_image_file("review-item", image.image_id) is not None


def test_audit_index_handles_large_history_without_rescanning(tmp_path):
    """F09：大数据集查询走索引，仅重放新增字节，分页不反复解析全部历史。"""
    import time

    audit = JsonlAuditLog(tmp_path / "audit.jsonl")
    for index in range(1200):
        audit.write(
            AuditEntry(
                event="reply.sent" if index % 3 == 0 else "message.recorded",
                actor="agent",
                target=f"buyer-{index % 40}",
                summary=f"第 {index} 条",
            )
        )
    started = time.perf_counter()
    count, entries = audit.query(event="reply.sent", limit=10, descending=True)
    elapsed = time.perf_counter() - started
    assert count == 400
    assert len(entries) == 10
    assert elapsed < 1.0
    # 第二次查询只重放新增字节，不重新解析全部历史。
    audit.write(AuditEntry(event="reply.sent", actor="agent", target="buyer-new"))
    count2, entries2 = audit.query(event="reply.sent", limit=1, descending=True)
    assert count2 == 401
    assert entries2[0].target == "buyer-new"


def test_recovery_api_contract_and_all_writes_are_audited(settings_factory):
    app = create_app(settings=settings_factory(), llm=FakeLLM([]))
    with TestClient(app) as client:
        assert client.get("/api/recovery").json() == {"count": 0, "jobs": []}
        assert "/api/recovery/{job_id}/resolve" in client.get("/openapi.json").json()["paths"]
        assert client.put("/api/items/review-item/knowledge", json={
            "notes": "合成资料", "aliases": [],
        }).status_code == 200
        entries = client.get("/api/audit?event=api.write.finished").json()["entries"]
        assert entries[0]["extra"]["path"] == "/api/items/review-item/knowledge"
        assert "合成资料" not in json.dumps(entries, ensure_ascii=False)


def test_recovery_api_exposes_and_resolves_failed_delivery_and_notice(settings_factory):
    app = create_app(settings=settings_factory(), llm=FakeLLM([]))
    with TestClient(app) as client:
        store = app.state.recovery
        text_job = asyncio.run(
            store.prepare(
                "buyer-recovery",
                "msg-recovery",
                "text",
                {"text": "合成聊天正文", "buyer_nick": "合成买家"},
            )
        )
        notice_job = asyncio.run(
            store.prepare(
                "buyer-recovery",
                "msg-recovery",
                "notice",
                {"text": "合成聊天正文", "buyer_nick": "合成买家", "item_id": None,
                 "image_urls": [], "reason": "send_unconfirmed"},
                part="escalation",
            )
        )

        listed = client.get("/api/recovery")
        assert listed.status_code == 200
        body = listed.json()
        assert body["count"] == 2
        assert {job["kind"] for job in body["jobs"]} == {"text", "notice"}
        assert all("payload" not in job for job in body["jobs"])
        assert "合成聊天正文" not in json.dumps(body, ensure_ascii=False)

        # 通知通道未确认：每次手动补发都会累计尝试次数，到上限后拒绝继续补偿。
        for expected_attempts in (1, 2, 3):
            response = client.post(f"/api/recovery/{notice_job['id']}/retry-notification")
            assert response.status_code == 200
            assert response.json()["attempts"] == expected_attempts
            assert response.json()["state"] == "pending"
        exhausted = client.post(f"/api/recovery/{notice_job['id']}/retry-notification")
        assert exhausted.status_code == 409

        resolved = client.post(
            f"/api/recovery/{text_job['id']}/resolve", json={"resolution": "confirmed"}
        )
        assert resolved.status_code == 200
        assert resolved.json()["state"] == "resolved"
        assert resolved.json()["reason"] == "confirmed"
        remaining = client.get("/api/recovery").json()
        assert remaining["count"] == 1
        assert remaining["jobs"][0]["id"] == notice_job["id"]

        audits = client.get("/api/audit?event=delivery.resolved").json()["entries"]
        assert audits[0]["extra"] == {"job_id": text_job["id"], "resolution": "confirmed"}
        writes = client.get("/api/audit?event=api.write.finished").json()["entries"]
        assert any(
            entry["extra"]["path"].endswith("/retry-notification") and entry["result"] == "error"
            for entry in writes
        )


def test_key_api_response_contracts_match_desktop_types(settings_factory):
    """契约门禁：关键接口字段与桌面端共享类型一致，缺字段或改名会被测试发现。"""
    app = create_app(settings=settings_factory(), llm=FakeLLM([]))
    with TestClient(app) as client:
        schemas = client.get("/openapi.json").json()
        expected = {
            "/api/recovery": {
                "RecoveryResponse": {"count", "jobs"},
                "RecoveryJobView": {
                    "id", "buyer_id", "kind", "part", "state", "attempts", "updated_at", "reason",
                },
            },
            "/api/audit": {"AuditResponse": {"count", "entries", "invalid_lines"}},
            "/api/sessions": {"SessionsResponse": {"count", "sessions"}},
            "/api/alerts": {"AlertsResponse": {"count", "alerts"}},
        }
        for path, models in expected.items():
            assert path in schemas["paths"], f"缺少接口 {path}"
            for model, fields in models.items():
                schema = schemas["components"]["schemas"][model]
                assert fields <= set(schema.get("properties", {})), f"{model} 字段不匹配"

        sessions = client.get("/api/sessions").json()
        assert set(sessions) == {"count", "sessions"}
        recovery = client.get("/api/recovery").json()
        assert set(recovery) == {"count", "jobs"}
        audit = client.get("/api/audit").json()
        assert set(audit) == {"count", "entries", "invalid_lines"}
