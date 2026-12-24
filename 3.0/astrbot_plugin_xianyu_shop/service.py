"""买家回复、接管、人工回信。会话正文只由宿主保存，KV 存处理状态和商品补充资料。"""

from __future__ import annotations

import asyncio
import json
from uuid import uuid4
from weakref import WeakValueDictionary

from astrbot.api.event import MessageChain
from astrbot.core.agent.message import Message

from .policy import build_prompt, classify, guard, redact

CONFIRM = "稍等，我帮您确认一下。"
CUSTOM = "收到您的定制需求，具体要求和能否制作还需要核实。"
HELP = (
    "用法 /xy list 或 /xy pause|resume|info 编号，/xy reply|item 编号 内容，/xy test 模拟实例 问题"
)


def _value(obj, key, default=None):
    return obj.get(key, default) if isinstance(obj, dict) else getattr(obj, key, default)


def completed_text(response):
    if (
        response.role != "assistant"
        or response.is_chunk
        or response.tools_call_name
        or _value(response, "tools_call_args")
        or _value(response, "tools_call_ids")
    ):
        return ""
    raw = _value(response, "raw_completion")
    if _value(raw, "status") in {"incomplete", "failed", "cancelled"}:
        return ""
    if _value(raw, "stop_reason") not in (None, "end_turn", "stop_sequence"):
        return ""
    choices = _value(raw, "choices") or _value(raw, "candidates")
    if choices:
        reason = _value(choices[0], "finish_reason", "stop")
        if str(_value(reason, "value", reason)).lower() != "stop":
            return ""
    return (response.completion_text or "").strip()


def _history(conversation):
    data = conversation.history or "[]"
    if isinstance(data, str):
        data = json.loads(data)
    result = []
    for part in data[-20:]:
        role, value = part.get("role"), part.get("content")
        if isinstance(value, list):
            value = "".join(p.get("text", "") for p in value if p.get("type") == "text")
        if role in ("user", "assistant") and isinstance(value, str) and value.strip():
            result.append(Message(role=role, content=redact(value)[:2000]))
    return result


class CustomerService:
    def __init__(self, plugin):
        self.plugin = plugin
        self.context = plugin.context
        self._locks = WeakValueDictionary()
        self._slots = asyncio.Semaphore(8)

    def lock(self, kind, ticket):
        return self._locks.setdefault((kind, ticket), asyncio.Lock())

    async def _state(self, ticket):
        return dict(await self.plugin.get_kv_data("ticket:" + ticket, {}) or {})

    async def _save(self, ticket, state):
        await self.plugin.put_kv_data("ticket:" + ticket, state)

    async def _notify(self, shop, route, reason, text):
        label = f"闲鱼 {shop.instance} · {route.ticket} · {reason}"
        if shop.operator:
            try:
                async with asyncio.timeout(10):
                    sent = await self.context.send_message(
                        shop.operator,
                        MessageChain().message(label + "\n" + redact(text)[:160]),
                    )
                if sent:
                    return True
            except Exception:
                pass
        self.plugin.logger.warning("待人工核对，通知未确认 %s", label)
        return False

    async def _draft(self, event, cid):
        shop, route = event.shop, event.route
        kind = classify(event.question, event.has_images)
        if kind != "normal":
            return (CUSTOM if kind == "customization" else CONFIRM), kind
        try:
            async with asyncio.timeout(shop.timeout):
                item, knowledge = {}, ""
                if route.item_id:
                    item = await shop.transport.item_info(route.item_id)
                    knowledge = await self.plugin.get_kv_data(self._item_key(shop, route), "")
                convo = await self.context.conversation_manager.get_conversation(
                    event.unified_msg_origin, cid
                )
                provider = shop.provider_id or await self.context.get_current_chat_provider_id(
                    umo=event.unified_msg_origin
                )
                response = await self.context.llm_generate(
                    chat_provider_id=provider,
                    prompt=event.question,
                    contexts=_history(convo),
                    system_prompt=build_prompt(item, knowledge or ""),
                )
                draft = completed_text(response)
                reason = guard(draft, item.get("price", ""))
                return (CONFIRM, reason) if reason else (draft, "")
        except Exception as exc:
            self.plugin.logger.warning("闲鱼候选回复不可用 (%s)", type(exc).__name__)
            return CONFIRM, "model_unavailable"

    @staticmethod
    def _item_key(shop, route):
        from .adapter import key_for

        return "item:" + key_for(shop.account, route.item_id)

    async def process(self, event):
        route, shop = event.route, event.shop
        ticket = route.ticket
        # 按会话串行调用模型，独立的发送锁允许运营在生成期间暂停。
        async with self.lock("turn", ticket), self._slots:
            if not shop.active:
                return
            try:
                await self._turn(event)
            except Exception as exc:
                self.plugin.logger.error("闲鱼会话 %s 中断 (%s)", ticket, type(exc).__name__)
                try:
                    async with self.lock("write", ticket):
                        state = await self._state(ticket)
                        state.update(paused=True, reason="processing_error")
                        await self._save(ticket, state)
                except Exception:
                    self.plugin.logger.error("闲鱼会话 %s 状态存储不可用", ticket)
                await self._notify(shop, route, "处理异常，请核对", event.question)

    async def _turn(self, event):
        shop, route, msg_id = event.shop, event.route, event.message_obj.message_id
        ticket = route.ticket
        cm = self.context.conversation_manager
        umo = event.unified_msg_origin
        async with self.lock("write", ticket):
            state = await self._state(ticket)
            seen = state.get("seen", [])
            if msg_id in seen:
                return
            cid = await cm.get_curr_conversation_id(umo) or await cm.new_conversation(umo)
            paused, epoch = state.get("paused", False), state.get("epoch", 0)
            # 写出前的记录也阻止进程重启后，结果未知的消息被自动补发。
            state.update(seen=[*seen[-1023:], msg_id], cid=cid, session=route.session_id)
            await self._save(ticket, state)

        draft, reason = ("", "paused") if paused else await self._draft(event, cid)
        async with self.lock("write", ticket):
            state = await self._state(ticket)
            active = shop.active and state.get("epoch", 0) == epoch and not state.get("paused")
            if paused or not active:
                draft, reason = "", "paused"
            elif reason:
                state.update(paused=True, reason=reason)
                await self._save(ticket, state)
            if draft:
                try:
                    await shop.transport.send(route.conversation_id, route.buyer_id, draft)
                except Exception:
                    draft, reason = "", "send_unconfirmed"
                    state.update(paused=True, reason=reason)
                    await self._save(ticket, state)
            if draft:
                await cm.add_message_pair(
                    cid,
                    {"role": "user", "content": event.question},
                    {"role": "assistant", "content": draft},
                )
            else:
                await cm.append_message(event.question, cid=cid, message_id=msg_id)
            self.plugin.logger.info("闲鱼 %s %s", ticket, reason or "auto_reply")
        if reason or shop.config["notify_every_message"] or (not shop.live and shop.operator):
            summary = event.question
            if draft:
                summary = f"{event.question[:70]}\n答复 {draft[:75]}"
            sent = await self._notify(shop, route, reason or "自动回复", summary)
            async with self.lock("write", ticket):
                state = await self._state(ticket)
                state["notice"] = "已提交" if sent else "待处理"
                await self._save(ticket, state)

    async def command(self, shops, line):
        parts = line.strip().split(maxsplit=3)
        if len(parts) < 2:
            return HELP
        op = parts[1]
        if op == "test" and len(parts) == 4:
            from .transport import Incoming, MockTransport

            mock = [
                s
                for s in shops
                if s.instance == parts[2] and isinstance(s.transport, MockTransport)
            ]
            if len(mock) != 1 or not 0 < len(parts[3]) <= 500:
                return "只允许对指定的模拟实例测试，问题长度须为 1 至 500 字。"
            await mock[0].transport.inject(Incoming("demo", "demo", uuid4().hex, parts[3]))
            return "模拟消息已入队，结果将发到当前运营会话。"
        if op == "list":
            output = []
            for shop in shops:
                for ticket in list(reversed(shop.routes))[:15]:
                    state = await self._state(ticket)
                    label = "人工" if state.get("paused") else "自动"
                    output.append(f"{shop.instance} {ticket} {label} {state.get('reason', '')}")
            return "\n".join(output) or "暂无活动会话。"
        if len(parts) < 3:
            return HELP
        ticket = parts[2]
        matches = [shop for shop in shops if ticket in shop.routes]
        if len(matches) != 1:
            return "没有唯一的活动会话，请核对编号。"
        shop = matches[0]
        async with self.lock("write", ticket):
            route = shop.routes.get(ticket)
            state = await self._state(ticket)
            if not shop.active or not route or state.get("session") != route.session_id:
                return "会话已变化，等待下一条咨询后重试。"
            if op == "info":
                return (
                    f"{ticket} {'人工' if state.get('paused') else '自动'} "
                    f"{state.get('reason', '')} 通知 {state.get('notice', '未请求')}"
                )
            if op in {"pause", "resume"} and len(parts) == 3:
                paused = op == "pause"
                state.update(
                    paused=paused,
                    reason="operator" if paused else "",
                    epoch=state.get("epoch", 0) + 1,
                )
                await self._save(ticket, state)
                return "已暂停。" if paused else "已恢复。"
            if op not in {"reply", "item"} or len(parts) != 4:
                return HELP
            text = parts[3].strip()
            if not text or redact(text) != text or len(text) > (200 if op == "reply" else 2000):
                return "内容为空、过长或包含敏感信息，未执行。"
            if op == "item":
                if not route.item_id:
                    return "当前会话没有商品编号。"
                await self.plugin.put_kv_data(self._item_key(shop, route), text)
                return "已更新当前商品的补充资料。"
            state.update(paused=True, reason="operator", epoch=state.get("epoch", 0) + 1)
            await self._save(ticket, state)
            try:
                await shop.transport.send(route.conversation_id, route.buyer_id, text)
            except Exception:
                state["reason"] = "send_unconfirmed"
                await self._save(ticket, state)
                return "写出结果未知，已暂停。请核对闲鱼后再决定是否重发。"
            writer = await self.context.conversation_manager.create_event_writer(state["cid"])
            await writer.append_message({"role": "assistant", "content": text})
            self.plugin.logger.info("闲鱼 %s operator_reply", ticket)
            return "人工回复已提交，自动回复保持暂停。"
