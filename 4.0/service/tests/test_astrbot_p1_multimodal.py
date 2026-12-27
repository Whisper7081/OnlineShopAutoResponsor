"""AstrBot P1-2：多模态 MessageChain、VLM 视觉理解分流与拟人分段发送离线测试。"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from agent.llm import ChatTurn, HttpLLMClient, ToolCompletion, format_turn_message
from agent.llm_tool_model import LLMClientToolModel, _to_chat_turns
from agent.tooling import ControlledToolAgent
from core.channel import MessageChain
from main import create_app
from pipeline import CUSTOMIZATION_REPLY, OutcomeStatus, parse_reply_chain
from tests.fakes import FakeLLM


def test_message_chain_parse_and_split() -> None:
    chain = parse_reply_chain("第一行\n\n第二行\n第三行\n第四行 [SEND_IMAGE:img_1]")
    assert chain.image_ids() == ("img_1",)
    assert chain.plain_text() == "第一行\n\n第二行\n第三行\n第四行"
    assert chain.split_text_chunks(max_chunks=3) == (
        "第一行",
        "第二行",
        "第三行\n第四行",
    )
    single = MessageChain.from_text("只有一句")
    assert single.split_text_chunks(max_chunks=3) == ("只有一句",)


@pytest.mark.asyncio
async def test_http_llm_multimodal_payload_format() -> None:
    seen: list[dict[str, Any]] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content.decode("utf-8")))
        return httpx.Response(
            200,
            json={"choices": [{"message": {"role": "assistant", "content": "看到了"}}]},
        )

    client = HttpLLMClient(
        api_key="k",
        base_url="https://mock.llm/v1",
        model="vision-model",
        transport=httpx.MockTransport(_handler),
    )
    try:
        plain = format_turn_message(ChatTurn(role="user", content="你好"))
        assert plain == {"role": "user", "content": "你好"}

        await client.complete(
            system="sys",
            turns=[
                ChatTurn(
                    role="user",
                    content="这张图是什么款式？",
                    image_urls=("https://img.example/a.jpg",),
                )
            ],
        )
        user_msg = seen[0]["messages"][1]
        assert isinstance(user_msg["content"], list)
        assert user_msg["content"][0] == {"type": "text", "text": "这张图是什么款式？"}
        assert user_msg["content"][1] == {
            "type": "image_url",
            "image_url": {"url": "https://img.example/a.jpg"},
        }
    finally:
        await client.aclose()


@pytest.mark.asyncio
async def test_tool_agent_and_fallback_preserve_image_urls() -> None:
    seen_native: list[Sequence[Mapping[str, Any]]] = []

    class _NativeCapableFake:
        async def complete(self, *, system: str, turns: Sequence[ChatTurn]) -> str:
            return "fallback"

        async def complete_with_tools(
            self,
            *,
            system: str,
            messages: Sequence[Mapping[str, Any]],
            tools: Sequence[Mapping[str, Any]],
        ) -> ToolCompletion:
            seen_native.append(messages)
            return ToolCompletion(content="图中是黑色手工皮夹。")

    agent = ControlledToolAgent(
        model=LLMClientToolModel(_NativeCapableFake()),
        base_system_prompt="[规则]",
    )
    res = await agent.run(
        umo="xianyu_default:buyer:b1",
        event_id="e1",
        buyer_id="b1",
        user_text="有现货吗",
        image_urls=("https://img.example/wallet.png",),
    )
    assert res.reply == "图中是黑色手工皮夹。"
    content = seen_native[0][-1]["content"]
    assert isinstance(content, list)
    assert content[1]["image_url"]["url"] == "https://img.example/wallet.png"

    # 验证回退为 ChatTurn 时也能无损提取 image_urls
    turns = _to_chat_turns(seen_native[0])
    assert turns[-1].content == "有现货吗"
    assert turns[-1].image_urls == ("https://img.example/wallet.png",)


def test_support_agent_vision_routing_gate(settings_factory) -> None:
    # A. 默认关闭：发图仍走定制固定话术
    app_off = create_app(
        settings=settings_factory(vision_understanding_enabled=False),
        llm=FakeLLM(["不应调用"]),
    )
    with TestClient(app_off) as client:
        r = client.post(
            "/api/simulate/inbound",
            json={
                "msg_id": "img-off-1",
                "buyer_id": "b-off",
                "text": "这个有现货吗",
                "image_urls": ["https://img.example/1.jpg"],
            },
        )
        assert r.status_code == 200
        assert r.json()["status"] == OutcomeStatus.CUSTOMIZATION_FORWARDED.value
        assert r.json()["reply"] == CUSTOMIZATION_REPLY

    # B. 开启视觉理解：纯图片咨询进 VLM 并透传 image_urls；显式含“定制”仍走定制链路
    seen_turns: list[list[ChatTurn]] = []

    class _SpyLLM:
        async def complete(self, *, system: str, turns: Sequence[ChatTurn]) -> str:
            seen_turns.append(list(turns))
            return "亲，这款目前有现货的。"

    app_on = create_app(
        settings=settings_factory(vision_understanding_enabled=True),
        llm=_SpyLLM(),
    )
    with TestClient(app_on) as client:
        r_vlm = client.post(
            "/api/simulate/inbound",
            json={
                "msg_id": "img-on-1",
                "buyer_id": "b-on",
                "text": "这个有现货吗",
                "image_urls": ["https://img.example/2.jpg"],
            },
        )
        assert r_vlm.status_code == 200
        assert r_vlm.json()["status"] == OutcomeStatus.REPLIED.value
        assert seen_turns[0][-1].image_urls == ("https://img.example/2.jpg",)

        r_cust = client.post(
            "/api/simulate/inbound",
            json={
                "msg_id": "img-on-2",
                "buyer_id": "b-on",
                "text": "按这张图定制刻字",
                "image_urls": ["https://img.example/3.jpg"],
            },
        )
        assert r_cust.status_code == 200
        assert r_cust.json()["status"] == OutcomeStatus.CUSTOMIZATION_FORWARDED.value


def test_support_agent_split_reply_sends_chunks(settings_factory) -> None:
    app = create_app(
        settings=settings_factory(humanlike_split_reply_enabled=True),
        llm=FakeLLM(["亲，这款有现货。\n头层牛皮材质。\n拍下后按规则安排哦。"]),
    )
    with TestClient(app) as client:
        res = client.post(
            "/api/simulate/inbound",
            json={"msg_id": "split-1", "buyer_id": "b-split", "text": "介绍一下"},
        )
        assert res.status_code == 200
        assert res.json()["status"] == OutcomeStatus.REPLIED.value
        sent = app.state.channel.sent
        assert [text for _buyer, text in sent] == [
            "亲，这款有现货。",
            "头层牛皮材质。",
            "拍下后按规则安排哦。",
        ]
