"""企业微信入站事件 worker。"""

from __future__ import annotations

import asyncio
from collections import OrderedDict

from core.audit import AuditEntry, AuditSink
from core.dispatcher import CommandDispatcher
from wecom.client import WecomClient
from wecom.events import parse_message
from wecom.gateway import WecomGateway


class WecomWorker:
    def __init__(
        self,
        *,
        gateway: WecomGateway,
        client: WecomClient,
        dispatcher: CommandDispatcher,
        audit: AuditSink,
        target_chat_id: str,
        bot_id: str,
        bot_name: str = "",
        dedupe_limit: int = 256,
    ) -> None:
        self._gateway = gateway
        self._client = client
        self._dispatcher = dispatcher
        self._audit = audit
        self._target = target_chat_id
        self._bot_id = bot_id
        self._bot_name = bot_name
        self._dedupe_limit = max(dedupe_limit, 1)
        self._seen: OrderedDict[str, None] = OrderedDict()

    async def run(self) -> None:
        async for payload in self._gateway.events():
            try:
                event = parse_message(
                    payload,
                    target_chat_id=self._target,
                    bot_id=self._bot_id,
                    bot_name=self._bot_name,
                )
                if event is None:
                    continue
                if event.event_id in self._seen:
                    self._audit.write(
                        AuditEntry(
                            event="wecom.command.duplicate",
                            actor=f"wecom:{event.sender_id}",
                            target=event.conversation_id,
                            msg_id=event.event_id,
                            summary="重复事件已忽略",
                            result="skipped",
                        )
                    )
                    continue
                self._seen[event.event_id] = None
                while len(self._seen) > self._dedupe_limit:
                    self._seen.popitem(last=False)
                outcome = await self._dispatcher.handle(event)
                if outcome.reply and event.reply_token:
                    await self._client.respond(event.reply_token, outcome.reply)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self._audit.write(
                    AuditEntry(
                        event="wecom.ws.event_error",
                        actor="wecom.ws",
                        summary=f"{type(exc).__name__}: {exc}"[:200],
                        result="error",
                    )
                )

    @property
    def gateway(self) -> WecomGateway:
        return self._gateway
