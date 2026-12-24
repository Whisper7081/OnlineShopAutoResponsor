"""用真实 AstrBot 在隔离目录加载插件，模拟买家与模型，禁止网络连接。"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
import sys
from importlib import import_module
from pathlib import Path
from unittest.mock import AsyncMock

PLUGIN = "astrbot_plugin_xianyu_shop"


def test_astrbot_host(tmp_path):
    # AstrBot 导入时会创建数据库、全局偏好与插件注册表。进程级隔离防止污染用户配置。
    source = Path(__file__).resolve().parents[1] / PLUGIN
    shutil.copytree(
        source,
        tmp_path / "data" / "plugins" / PLUGIN,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".env"),
    )
    keep = {"PATH", "WINDIR", "SYSTEMROOT", "TEMP", "TMP", "TMPDIR", "LANG", "LC_ALL"}
    env = {k: v for k, v in os.environ.items() if k.upper() in keep}
    env.update(
        ASTRBOT_ROOT=str(tmp_path),
        HOME=str(tmp_path),
        USERPROFILE=str(tmp_path),
        HF_HUB_OFFLINE="1",
    )
    result = subprocess.run(
        [sys.executable, "-I", "-B", "-X", "utf8", str(Path(__file__).resolve())],
        check=False,
        cwd=tmp_path,
        env=env,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=90,
    )
    assert result.returncode == 0, (result.stdout + result.stderr)[-6000:]


def _isolate_host():
    root = Path(os.environ["ASTRBOT_ROOT"]).resolve()
    assert root == Path.cwd().resolve()
    assert not (root / "data" / "data_v4.db").exists()
    sys.path.insert(0, str(root))

    def block_network(event, args):
        if event in {"socket.connect", "socket.sendto", "socket.getaddrinfo"}:
            raise AssertionError("离线测试禁止联网")

    sys.addaudithook(block_network)
    return root


async def _exercise_host():
    root = _isolate_host()
    from astrbot.core import astrbot_config, db_helper, sp
    from astrbot.core.conversation_mgr import ConversationManager
    from astrbot.core.pipeline.context import PipelineContext
    from astrbot.core.pipeline.process_stage.stage import ProcessStage
    from astrbot.core.pipeline.waking_check.stage import WakingCheckStage
    from astrbot.core.platform.manager import PlatformManager
    from astrbot.core.provider.entities import LLMResponse
    from astrbot.core.star.context import Context
    from astrbot.core.star.star_manager import PluginManager
    from astrbot.core.utils.metrics import Metric

    assert Path(db_helper.db_path) == root / "data" / "data_v4.db"
    Metric.upload = AsyncMock()
    await db_helper.initialize()
    await sp.initialize()
    queue = asyncio.Queue()
    platforms = PlatformManager(astrbot_config, queue)
    cm = ConversationManager(db_helper)
    ctx = Context(
        event_queue=queue,
        config=astrbot_config,
        db=db_helper,
        platform_manager=platforms,
        conversation_manager=cm,
        provider_manager=None,
        message_history_manager=None,
        persona_manager=None,
        astrbot_config_mgr=None,
        knowledge_base_manager=None,
        cron_manager=None,
    )
    ctx.get_config = lambda umo=None: astrbot_config
    ctx.get_current_chat_provider_id = AsyncMock(return_value="offline")
    ctx.llm_generate = AsyncMock(
        side_effect=[
            LLMResponse(role="assistant", completion_text=text)
            for text in (
                "这款是棉质的。",
                "建议轻柔手洗。",
                "这款是蓝色的。",
                "只要29元。",
            )
        ]
    )
    plugins = PluginManager(ctx, astrbot_config)

    async def start_shop():
        loaded, error = await plugins.reload(PLUGIN, load_if_missing=True)
        assert loaded, error
        plugin = ctx.get_registered_star(PLUGIN).star_cls
        assert type(plugin).__name__ == "XianyuShop"
        incoming = import_module(f"data.plugins.{PLUGIN}.transport").Incoming
        await platforms.load_platform(
            {"id": "testshop", "type": "xianyu_shop", "enable": True, "mode": "mock"}
        )
        shop = ctx.get_platform_inst("testshop")
        assert shop is not None
        # 模拟通道连接没有 I/O，给管理器新建的平台任务一次调度机会。
        await asyncio.sleep(0)
        assert shop.active
        shop.transport.items["cotton"] = {
            "title": "棉布袋",
            "price": "99",
            "description": "纯棉",
        }
        return plugin, incoming, shop

    try:
        plugin, incoming, shop = await start_shop()
        config = PipelineContext(
            astrbot_config, plugins, "default", agent_runtimes={"astrbot": None}
        )
        wake, process = WakingCheckStage(), ProcessStage()
        await wake.initialize(config)
        await process.initialize(config)

        async def deliver(mid, question, item="cotton", chat="chat-A"):
            await shop.transport.inject(incoming("buyer", chat, mid, question, item))
            event = await asyncio.wait_for(queue.get(), timeout=3)
            assert event.unified_msg_origin.startswith("testshop:FriendMessage:")
            await wake.process(event)
            assert not event.is_admin() and not event.is_at_or_wake_command
            handlers = event.get_extra("activated_handlers")
            assert [h.handler_name for h in handlers] == ["on_buyer"]
            async for _ in process.process(event):
                pass
            return event.unified_msg_origin

        first = await deliver("1", "是什么材质？")
        followup = await deliver("2", "怎么洗？", item="")
        assert first == followup
        assert shop.transport.sent == [
            ("chat-A", "buyer", "这款是棉质的。"),
            ("chat-A", "buyer", "建议轻柔手洗。"),
        ]
        assert "这款是棉质的。" in str(ctx.llm_generate.await_args.kwargs["contexts"])
        await deliver("1", "是什么材质？")
        assert ctx.llm_generate.await_count == len(shop.transport.sent) == 2
        second = await deliver("3", "什么颜色？", item="blue", chat="chat-B")
        assert second != first
        assert "棉质" not in str(ctx.llm_generate.await_args.kwargs["contexts"])
        assert shop.transport.sent[-1] == ("chat-B", "buyer", "这款是蓝色的。")

        # 换一个宿主管理器重新读取会话，避免只验证插件的内存状态。
        await sp.flush()
        restored = ConversationManager(db_helper)
        cid = await restored.get_curr_conversation_id(first)
        assert cid and cid != await restored.get_curr_conversation_id(second)
        conversation = await restored.get_conversation(first, cid)
        history = json.loads(conversation.history)
        assert [m["role"] for m in history] == ["user", "assistant"] * 2
        assert "棉质" in str(history) and "蓝色" not in str(history)

        await deliver("4", "这个多少钱？")
        assert all("29" not in text for _, _, text in shop.transport.sent)
        assert len(shop.transport.sent) == 4
        ticket = next(
            route.ticket for route in shop.routes.values() if route.conversation_id == "chat-A"
        )
        await sp.flush()
        record = await db_helper.get_preference("plugin", plugin.plugin_id, "ticket:" + ticket)
        assert record.value["val"]["paused"] is True
        sent_before = len(shop.transport.sent)
        await deliver("5", "还在吗？")
        assert len(shop.transport.sent) == sent_before
        assert ctx.llm_generate.await_count == 4
        await deliver("6", "/xy resume all", chat="chat-C")
        assert ctx.llm_generate.await_count == 4
        assert queue.empty()
        await platforms.terminate_platform("testshop")
        assert not shop.active
        assert ctx.get_platform_inst("testshop") is None

        # 先停平台，再通过宿主重载插件。会话和人工接管应保持，重复投递不再入库。
        previous = plugin
        plugin, incoming, shop = await start_shop()
        assert plugin is not previous
        before = await restored.get_conversation(first, cid)
        assert await deliver("5", "还在吗？") == first
        after = await restored.get_conversation(first, cid)
        assert before.history == after.history
        await deliver("7", "你好？")
        assert shop.transport.sent == []
        assert ctx.llm_generate.await_count == 4
        latest = await restored.get_conversation(first, cid)
        assert "你好？" in str(json.loads(latest.history))
        # 人工答复须使用宿主原有会话，仅追加一条 assistant 记录。
        result = await plugin.service.command([shop], f"/xy reply {ticket} 已核实，是纯棉。")
        assert "已提交" in result and shop.transport.sent == [
            ("chat-A", "buyer", "已核实，是纯棉。")
        ]
        updated = await restored.get_conversation(first, cid)
        messages = json.loads(updated.history)
        assert len(messages) == len(json.loads(latest.history)) + 1
        assert messages[-1]["role"] == "assistant" and "已核实" in str(messages[-1])
        await platforms.terminate_platform("testshop")
        await plugin.terminate()
    finally:
        await platforms.terminate()
        await sp.close()
        await db_helper.engine.dispose()


if __name__ == "__main__":
    asyncio.run(_exercise_host())
