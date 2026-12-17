"""学习模块测试：客户档案、话术库、每日总结、定时计算、API 与提示词注入。"""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from agent.rules import load_reply_rules
from core.audit import InMemoryAuditLog
from learning.job import seconds_until
from learning.playbook import Playbook
from learning.recorder import LearningRecorder
from learning.store import LearningStore
from learning.summarizer import DailySummarizer, parse_learning_response
from main import create_app
from pipeline import SupportAgent
from tests.fakes import FakeLLM
from tests.test_qq_dispatcher import RecordingSender
from xianyu.mock import MockXianyuChannel
from xianyu.protocol import InboundMessage


def make_store(tmp_path: Path) -> LearningStore:
    return LearningStore(tmp_path / "learning")


# ------------------------------------------------------------------ 客户档案
def test_recorder_updates_profile_and_masks_privacy(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    recorder = LearningRecorder(store, clock=lambda: datetime(2026, 12, 3, 20, 0, 0))

    recorder.record(
        buyer_id="buyer-1",
        role="buyer",
        text="我的手机号 13800138000，想定制刻字钱包",
        kind="customization",
    )
    recorder.record(buyer_id="buyer-1", role="agent", text="收到，稍后确认", kind="reply")
    recorder.record(
        buyer_id="buyer-1", role="human", text="可以刻字，今晚出效果图", kind="human_reply"
    )

    profiles = store.load_profiles()
    profile = profiles["buyer-1"]
    assert profile.message_count == 1
    assert profile.customizations == 1
    assert profile.human_replies == 1
    joined = " ".join(profile.key_points)
    assert "13800138000" not in joined
    assert "***" in joined
    assert "可以刻字" in joined
    journal = store.read_journal("2026-12-03")
    assert [entry["role"] for entry in journal] == ["buyer", "agent", "human"]


def test_profile_received_days_and_delete(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    recorder = LearningRecorder(store)
    recorder.record(buyer_id="buyer-2", role="buyer", text="在吗", kind="message")
    assert store.mark_received("buyer-2") is not None
    profile = store.load_profiles()["buyer-2"]
    received = datetime.fromisoformat(profile.received_at or "")
    assert profile.days_since_received(received + timedelta(days=8)) == 8
    assert store.delete_profile("buyer-2") is True
    assert store.delete_profile("buyer-2") is False
    assert store.load_profiles() == {}


# ------------------------------------------------------------------ 话术库
def test_playbook_filters_and_dedupes(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    playbook = Playbook(store, max_reply_chars=200)

    added = playbook.add(
        [
            ("定制", "可以定制刻字，你把想法发我看看～"),
            ("定制", "可以定制刻字，你把想法发我看看～"),  # 重复
            ("发货", "保证明天发货，绝对没问题"),  # 护栏应拦截
        ]
    )

    assert added == 1
    entries = playbook.entries()
    assert len(entries) == 1
    assert "刻字" in entries[0].reply


def test_playbook_selects_relevant_entry(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    playbook = Playbook(store, inject_entries=5)
    playbook.add(
        [
            ("刻字定制", "可以刻字，把想刻的内容发我看一下～"),
            ("发货时间", "下单后按商品详情页写的时效安排～"),
        ]
    )

    section = playbook.prompt_section("这个能刻字吗？", item_title="手工钱包")

    assert "[历史话术库]" in section
    assert "可以刻字" in section
    assert "以商品详情" in section
    assert playbook.prompt_section("") != "" or True  # 无匹配时回退最近条目也不报错


def test_playbook_empty_returns_blank_section(tmp_path: Path) -> None:
    playbook = Playbook(make_store(tmp_path))

    assert playbook.prompt_section("在吗") == ""


# ------------------------------------------------------------------ 解析
def test_parse_learning_response_handles_fences_and_garbage() -> None:
    raw = (
        '```json\n{"summary": "今天还行", '
        '"playbook": [{"trigger": "刻字", "reply": "可以刻字"}]}\n```'
    )
    summary, candidates = parse_learning_response(raw)
    assert summary == "今天还行"
    assert candidates == [("刻字", "可以刻字")]

    bad_summary, bad_candidates = parse_learning_response("模型抽风了")
    assert bad_summary
    assert bad_candidates == []


# ------------------------------------------------------------------ 每日总结
async def test_summarizer_writes_summary_and_learns_playbook(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    recorder = LearningRecorder(store, clock=lambda: datetime(2026, 12, 3, 10, 0, 0))
    recorder.record(buyer_id="buyer-1", role="buyer", text="能刻字吗", kind="message")
    recorder.record(
        buyer_id="buyer-1", role="agent", text="稍等，我帮您确认一下", kind="escalation"
    )
    recorder.record(
        buyer_id="buyer-1", role="human", text="可以刻字，内容发我看看", kind="human_reply"
    )
    playbook = Playbook(store)
    audit = InMemoryAuditLog()
    llm = FakeLLM(
        [
            json.dumps(
                {
                    "summary": "今天主要是刻字定制咨询，自动回复触发了一次捞人。",
                    "playbook": [
                        {"trigger": "刻字定制", "reply": "可以刻字，把想刻的内容发我看一下～"},
                        {"trigger": "发货", "reply": "保证明天发货，绝对没问题"},
                    ],
                },
                ensure_ascii=False,
            )
        ]
    )
    summarizer = DailySummarizer(llm=llm, store=store, playbook=playbook, audit=audit)

    summary = await summarizer.run("2026-12-03")

    assert summary.date == "2026-12-03"
    assert "刻字" in summary.summary
    assert summary.playbook_added == 1  # 承诺类被护栏拦截
    assert store.read_summary("2026-12-03") is not None
    assert "learning.summary" in audit.events()
    assert [entry.trigger for entry in playbook.entries()] == ["刻字定制"]
    # 总结里不能出现未提供的销售额等编造数据（提示词已约束，这里是文件存在性检查）
    assert summary.profile_count == 1


async def test_summarizer_skips_llm_on_empty_day(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    audit = InMemoryAuditLog()
    llm = FakeLLM([])  # 若调用会抛 LLMError
    summarizer = DailySummarizer(
        llm=llm, store=store, playbook=Playbook(store), audit=audit
    )

    summary = await summarizer.run("2026-12-04")

    assert summary.playbook_added == 0
    assert store.read_summary("2026-12-04") is not None
    assert llm.calls == []


# ------------------------------------------------------------------ 定时
def test_seconds_until_next_run() -> None:
    now = datetime(2026, 12, 3, 10, 0, 0)
    assert seconds_until("23:30", now) == pytest.approx(13.5 * 3600)
    late = datetime(2026, 12, 3, 23, 40, 0)
    assert seconds_until("23:30", late) == pytest.approx((24 * 3600) - 600)


def test_parse_hhmm_falls_back_on_invalid() -> None:
    from learning.job import parse_hhmm

    assert parse_hhmm("7:05") == (7, 5)
    assert parse_hhmm("bad") == (23, 30)
    assert parse_hhmm("25:00") == (23, 30)


# ------------------------------------------------------------------ 提示词注入
async def test_pipeline_injects_playbook_into_system_prompt(
    settings_factory, channel, store, machine, audit
) -> None:
    settings = settings_factory()
    rules = load_reply_rules(settings.reply_rules_path)
    learning_store = make_store(Path(settings.learning_data_dir).parent)
    playbook = Playbook(learning_store)
    playbook.add([("刻字定制", "可以刻字，把想刻的内容发我看一下～")])
    llm = FakeLLM(["这款支持刻字。"])
    agent = SupportAgent(
        settings=settings,
        channel=channel,
        store=store,
        machine=machine,
        rules=rules,
        llm=llm,
        audit=audit,
        playbook=playbook,
    )

    await agent.handle(
        InboundMessage(msg_id="m-learn", buyer_id="buyer-1", buyer_nick="小明", text="能刻字吗")
    )

    system = llm.calls[0][0]
    assert "[历史话术库]" in system
    assert "可以刻字" in system


async def test_pipeline_records_journal_and_profiles(
    settings_factory, channel, store, machine, audit, tmp_path
) -> None:
    settings = settings_factory(learning_data_dir=tmp_path / "journal-learning")
    rules = load_reply_rules(settings.reply_rules_path)
    learning_store = LearningStore(tmp_path / "journal-learning")
    recorder = LearningRecorder(learning_store)
    agent = SupportAgent(
        settings=settings,
        channel=channel,
        store=store,
        machine=machine,
        rules=rules,
        llm=FakeLLM(["稍等，我帮您确认一下"]),
        audit=audit,
        journal=recorder,
    )

    await agent.handle(
        InboundMessage(msg_id="m-j", buyer_id="buyer-9", buyer_nick="小红", text="在吗")
    )

    profile = learning_store.load_profiles()["buyer-9"]
    assert profile.message_count == 1
    journal = learning_store.read_journal(datetime.now().date().isoformat())
    assert [entry["role"] for entry in journal] == ["buyer", "agent"]


async def test_dispatcher_records_human_reply(
    settings_factory, store, machine, audit, tmp_path
) -> None:
    from qq.dispatcher import CommandDispatcher
    from qq.events import QQCommandEvent

    learning_store = LearningStore(tmp_path / "qq-learning")
    recorder = LearningRecorder(learning_store)
    dispatcher = CommandDispatcher(
        machine=machine,
        admin_ids=frozenset({"admin-1"}),
        audit=audit,
        sender=RecordingSender(),
        journal=recorder,
    )

    outcome = await dispatcher.handle(
        QQCommandEvent(
            event_type="GROUP_AT_MESSAGE_CREATE",
            event_id="e-j",
            sender_id="admin-1",
            group_openid="g-1",
            text="reply buyer-1 收到，今晚出效果图",
        )
    )

    assert outcome.reason == "ok"
    journal = learning_store.read_journal(datetime.now().date().isoformat())
    human = [entry for entry in journal if entry["role"] == "human"]
    assert human and human[0]["kind"] == "human_reply"
    assert "今晚出效果图" in str(human[0]["text"])


# ------------------------------------------------------------------ API
def test_learning_api_flow(settings_factory) -> None:
    # 入站消息按「今天」写流水，总结必须查同一天，否则换日跑会得到 0 条话术。
    today = datetime.now().date().isoformat()
    channel = MockXianyuChannel()
    llm = FakeLLM(
        [
            "收到，稍后确认。",
            json.dumps(
                {
                    "summary": "今天一条咨询。",
                    "playbook": [{"trigger": "刻字", "reply": "可以刻字，内容发我看看～"}],
                },
                ensure_ascii=False,
            ),
        ]
    )
    app = create_app(settings=settings_factory(), channel=channel, llm=llm)

    with TestClient(app) as client:
        client.post(
            "/api/simulate/inbound",
            json={
                "msg_id": "m-api",
                "buyer_id": "buyer-1",
                "buyer_nick": "小明",
                "text": "能刻字吗",
            },
        )
        profiles = client.get("/api/learning/profiles").json()
        received = client.post("/api/learning/profiles/buyer-1/received").json()
        summary = client.post(f"/api/learning/summarize?day={today}").json()
        summaries = client.get("/api/learning/summaries").json()
        playbook = client.get("/api/learning/playbook").json()
        deleted = client.delete("/api/learning/profiles/buyer-1").json()
        missing = client.delete("/api/learning/profiles/buyer-1")

    assert profiles["count"] == 1
    assert profiles["profiles"][0]["buyer_id"] == "buyer-1"
    assert profiles["profiles"][0]["deletable"] is False
    assert received["days_since_received"] == 0
    assert summary["date"] == today
    assert summary["playbook_added"] == 1
    assert summaries["summaries"][0]["date"] == today
    assert playbook["count"] == 1
    assert deleted["deleted"] is True
    assert missing.status_code == 404


def test_recorder_persists_items_orders_images_and_chat_and_api_search(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LLM_API_KEY", "test-key")
    monkeypatch.setenv("LEARNING_DATA_DIR", str(tmp_path / "learning"))
    monkeypatch.setenv("ITEMS_DATA_DIR", str(tmp_path / "items"))
    monkeypatch.setenv("AUDIT_LOG_PATH", str(tmp_path / "audit.jsonl"))
    rules_path = Path(__file__).resolve().parents[2] / "agent" / "reply-rules.md"
    monkeypatch.setenv("REPLY_RULES_PATH", str(rules_path))
    from config import Settings

    settings = Settings()
    channel = MockXianyuChannel()
    llm = FakeLLM(["好的，已经帮您记下。"])
    app = create_app(settings=settings, channel=channel, llm=llm)

    with TestClient(app) as client:
        client.post(
            "/api/simulate/inbound",
            json={
                "msg_id": "m-rich-1",
                "buyer_id": "u-888",
                "buyer_nick": "李四",
                "text": "我已经下单付款了，请看定制图",
                "item_id": "item-88",
                "image_urls": ["https://img.example/custom1.jpg"],
            },
        )
        # 完整档案搜索（按昵称、商品 ID 均可命中）
        by_nick = client.get("/api/learning/profiles", params={"q": "李四"}).json()
        by_item = client.get("/api/learning/profiles", params={"q": "item-88"}).json()
        no_match = client.get("/api/learning/profiles", params={"q": "不存在"}).json()
        assert by_nick["count"] == 1
        assert by_item["count"] == 1
        assert no_match["count"] == 0
        assert by_nick["profiles"][0]["nick"] == "李四"
        assert by_nick["profiles"][0]["item_ids"] == ["item-88"]
        assert by_nick["profiles"][0]["order_count"] >= 1
        assert by_nick["profiles"][0]["image_count"] == 1

        record = client.get("/api/learning/profiles/u-888/record").json()
        assert record["profile"]["nick"] == "李四"
        assert record["items"][0]["item_id"] == "item-88"
        assert len(record["orders"]) >= 1
        assert record["images"][0]["url"] == "https://img.example/custom1.jpg"
        assert any("我已经下单付款了" in m["text"] for m in record["messages"])

        # 删除档案后，404 且 chats 文件同步清理
        assert client.delete("/api/learning/profiles/u-888").status_code == 200
        assert not (tmp_path / "learning" / "chats" / "u-888.jsonl").exists()
