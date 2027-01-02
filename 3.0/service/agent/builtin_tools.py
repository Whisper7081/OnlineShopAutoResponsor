"""受控 Tool-Calling Agent 的 6 个内置白名单工具装配。

只读工具（3 个）：
- `get_item_knowledge(item_id)`
- `get_buyer_context(buyer_id)`
- `search_reply_rules(query)`

写入 / 协作工具（3 个，由 ControlledToolAgent 强制写审计）：
- `save_customer_note(text)`
- `extract_order_draft(item_id, specs, quantity, note)`
- `request_human_takeover(reason)`
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping
from datetime import UTC, datetime
from typing import Any

from agent.context import redact
from agent.rag import HybridRetriever, RagDocument
from agent.rules import ReplyRules, _split_sections
from agent.tooling import FunctionTool, make_takeover_tool
from core.agent import AgentTool, ToolAccess, ToolResult, ToolSpec
from core.context import BuyerContextProvider
from core.notify import EscalationNotice, Notifier
from core.turn import current_turn
from items_kb import ItemKnowledgeStore
from learning.models import BuyerOrderRecord, BuyerProfile
from learning.store import LearningStore
from session.machine import SessionMachine
from session.models import SessionState

__all__ = ["build_builtin_tools"]

OrderDraftSink = Callable[[dict[str, Any]], Awaitable[None]]


def _now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _format_item_record(rec: Any) -> str:
    parts = [
        f"商品ID: {rec.item_id}",
        f"标题: {rec.title or '未提供'}",
        f"价格: {rec.price or '未提供'}",
        f"成色: {rec.condition or '未提供'}",
        f"描述: {rec.description or '未提供'}",
        f"补充说明: {rec.notes or '未提供'}",
    ]
    if rec.attributes:
        attrs = "；".join(f"{k}={v}" for k, v in rec.attributes.items())
        parts.append(f"属性: {attrs}")
    return "\n".join(parts)


def _build_item_knowledge_tool(
    items_kb: ItemKnowledgeStore | None,
    retriever: HybridRetriever | None = None,
) -> FunctionTool:
    active_retriever = retriever or HybridRetriever()

    async def _run(args: Mapping[str, Any], _umo: str, _buyer_id: str) -> ToolResult:
        if items_kb is None:
            return ToolResult(ok=False, output="商品资料库未启用", summary="知识库未启用")
        item_id = str(args.get("item_id") or "").strip()
        query = str(args.get("query") or "").strip()
        if not item_id and not query:
            items = items_kb.list_items()[:10]
            if not items:
                return ToolResult(ok=True, output="当前商品资料库为空", summary="知识库为空")
            lines = [
                f"- {it.item_id}: {it.title or '未提供'} (价格: {it.price or '未提供'})"
                for it in items
            ]
            return ToolResult(
                ok=True,
                output="商品目录（前 10 条）：\n" + "\n".join(lines),
                summary=f"列出 {len(items)} 个商品目录",
            )
        if item_id:
            rec = items_kb.get_item(item_id)
            if rec is None:
                return ToolResult(
                    ok=True,
                    output=f"未找到商品 {item_id} 的本地资料，禁止编造商品属性或价格。",
                    summary=f"未找到商品 {item_id}",
                )
            return ToolResult(
                ok=True,
                output=_format_item_record(rec),
                summary=f"命中商品 {rec.item_id}",
            )
        all_items = items_kb.list_items()
        if not all_items:
            return ToolResult(ok=True, output="当前商品资料库为空", summary="知识库为空")
        by_id = {it.item_id: it for it in all_items}
        docs = [
            RagDocument(
                doc_id=it.item_id,
                title=it.title or it.item_id,
                content="\n".join(
                    [
                        " ".join(it.aliases),
                        it.description,
                        it.notes,
                        "；".join(f"{k}={v}" for k, v in it.attributes.items()),
                    ]
                ),
            )
            for it in all_items
        ]
        hits = await active_retriever.search(query, docs, top_k=3)
        if not hits:
            return ToolResult(
                ok=True,
                output=f"未检索到与 {query!r} 相关的商品资料，禁止编造商品属性或价格。",
                summary="未命中商品",
            )
        rendered = "\n\n".join(_format_item_record(by_id[h.doc.doc_id]) for h in hits)
        return ToolResult(
            ok=True,
            output=rendered,
            summary=f"RAG 命中 {len(hits)} 个商品 ({hits[0].doc.doc_id})",
        )

    return FunctionTool(
        spec=ToolSpec(
            name="get_item_knowledge",
            description=(
                "只读查询本地商品知识库（支持按 item_id 精确查询或 query 模糊检索；留空返回目录）"
            ),
            access=ToolAccess.READ,
            parameters={
                "item_id": {"type": "string", "description": "商品 ID，可留空"},
                "query": {"type": "string", "description": "按标题/别名/补充说明检索关键词"},
            },
        ),
        handler=_run,
    )


def _build_buyer_context_tool(provider: BuyerContextProvider | None) -> FunctionTool:
    async def _run(args: Mapping[str, Any], _umo: str, buyer_id: str) -> ToolResult:
        if provider is None:
            return ToolResult(ok=False, output="买家上下文提供者未启用", summary="上下文未启用")
        # 安全边界：只允许读取当前会话买家，忽略模型传入的任意 buyer_id，
        # 避免提示注入诱导 Agent 读取其他买家的历史。
        target = buyer_id.strip()
        if not target:
            return ToolResult(ok=False, output="缺少当前会话 buyer_id", summary="缺少 buyer_id")
        requested = str(args.get("buyer_id") or "").strip()
        if requested and requested != target:
            return ToolResult(
                ok=False,
                output="拒绝读取其他买家上下文：只允许查询当前会话买家",
                summary="拒绝跨买家上下文读取",
            )
        ctx = await provider.load(target)
        if ctx is None:
            return ToolResult(
                ok=True,
                output=f"未找到买家 {target} 的历史会话",
                summary="无历史会话",
            )
        lines = [
            f"buyer_id: {ctx.buyer_id}",
            f"会话状态: {ctx.state}",
            f"暂停原因: {ctx.pause_reason or '无'}",
            f"关联商品: {ctx.item_id or '未提供'} / {ctx.item_title or '未提供'}",
            f"最近真人口径: {ctx.last_human_reply or '无'}",
        ]
        if ctx.profile_memory:
            lines.append(ctx.profile_memory)
        if ctx.recent_messages:
            lines.append("最近消息:")
            for role, text in ctx.recent_messages:
                lines.append(f"  - [{role}] {text}")
        return ToolResult(
            ok=True,
            output="\n".join(lines),
            summary=f"读取买家上下文 (state={ctx.state})",
        )

    return FunctionTool(
        spec=ToolSpec(
            name="get_buyer_context",
            description=(
                "只读查询当前买家历史会话状态、最近脱敏消息与最近真人口径（不接受其他买家 ID）"
            ),
            access=ToolAccess.READ,
            parameters={},
        ),
        handler=_run,
    )


def _build_search_rules_tool(
    get_rules: Callable[[], ReplyRules],
    retriever: HybridRetriever | None = None,
) -> FunctionTool:
    active_retriever = retriever or HybridRetriever()

    async def _run(args: Mapping[str, Any], _umo: str, _buyer_id: str) -> ToolResult:
        query = str(args.get("query") or "").strip()
        rules = get_rules()
        sections = _split_sections(rules.text)
        if not query:
            titles = [title for title, _ in sections]
            return ToolResult(
                ok=True,
                output="规则章节目录：" + "、".join(titles),
                summary=f"返回 {len(titles)} 个规则章节",
            )
        docs = [
            RagDocument(doc_id=f"rule-{idx}", title=title, content=body)
            for idx, (title, body) in enumerate(sections)
        ]
        hits = await active_retriever.search(query, docs, top_k=3)
        if not hits:
            return ToolResult(
                ok=True,
                output=f"未在回复规则中检索到与 {query!r} 相关的条款。",
                summary="未命中规则条款",
            )
        rendered = "\n\n".join(f"## {h.doc.title}\n{h.doc.content}" for h in hits)
        return ToolResult(
            ok=True,
            output=rendered,
            summary=f"命中 {len(hits)} 条规则 ({hits[0].doc.title})",
        )

    return FunctionTool(
        spec=ToolSpec(
            name="search_reply_rules",
            description="只读检索 agent/reply-rules.md 中的相关客服条款（BM25/混合 RAG）",
            access=ToolAccess.READ,
            parameters={
                "query": {"type": "string", "description": "关键词或口语问法，留空返回章节目录"}
            },
        ),
        handler=_run,
    )


def _build_save_customer_note_tool(learning_store: LearningStore | None) -> FunctionTool:
    async def _run(args: Mapping[str, Any], _umo: str, buyer_id: str) -> ToolResult:
        raw_note = str(args.get("text") or "").strip()
        if not raw_note:
            return ToolResult(ok=False, output="备注内容不能为空", summary="备注为空")
        safe_note = redact(" ".join(raw_note.split()))[:160]
        if learning_store is None:
            return ToolResult(
                ok=False,
                output="本地学习档案未启用，未能持久化备注",
                summary="档案未启用",
            )
        profiles = learning_store.load_profiles()
        existing = profiles.get(buyer_id)
        now = _now_iso()
        if existing is None:
            updated = BuyerProfile(
                buyer_id=buyer_id,
                key_points=(safe_note,),
                first_seen=now,
                last_seen=now,
            )
        else:
            points = list(existing.key_points)
            if safe_note not in points:
                points.append(safe_note)
            updated = BuyerProfile(
                buyer_id=existing.buyer_id,
                nick=existing.nick,
                message_count=existing.message_count,
                customizations=existing.customizations,
                human_replies=existing.human_replies,
                key_points=tuple(points[-20:]),
                first_seen=existing.first_seen,
                last_seen=now,
                received_at=existing.received_at,
                item_ids=existing.item_ids,
                orders=existing.orders,
                images=existing.images,
            )
        profiles[buyer_id] = updated
        learning_store.save_profiles(profiles)
        return ToolResult(
            ok=True,
            output=f"已脱敏保存客户备注：{safe_note}",
            summary=f"保存备注: {safe_note}",
        )

    return FunctionTool(
        spec=ToolSpec(
            name="save_customer_note",
            description="将脱敏后的业务要点写入本地买家档案（写审计）",
            access=ToolAccess.WRITE,
            parameters={"text": {"type": "string", "description": "业务备注（禁止含敏感隐私）"}},
        ),
        handler=_run,
    )


def _build_extract_order_draft_tool(
    learning_store: LearningStore | None,
    on_draft: OrderDraftSink | None = None,
) -> FunctionTool:
    async def _run(args: Mapping[str, Any], umo: str, buyer_id: str) -> ToolResult:
        item_id = str(args.get("item_id") or "").strip() or None
        specs = redact(str(args.get("specs") or "").strip()) or "未提供"
        quantity = str(args.get("quantity") or "").strip() or "未提供"
        note = redact(str(args.get("note") or "").strip()) or "未提供"
        stamp = _now_iso()
        draft: dict[str, Any] = {
            "umo": umo,
            "buyer_id": buyer_id,
            "item_id": item_id or "未提供",
            "specs": specs,
            "quantity": quantity,
            "note": note,
            "ts": stamp,
        }
        summary = f"草稿 item={draft['item_id']} 规格={specs} 数量={quantity}"
        if learning_store is not None:
            profiles = learning_store.load_profiles()
            existing = profiles.get(buyer_id)
            record = BuyerOrderRecord(
                order_id=f"draft-{stamp}",
                ts=stamp,
                kind="order_draft",
                item_id=item_id,
                summary=summary[:160],
                status="draft",
            )
            if existing is None:
                updated = BuyerProfile(
                    buyer_id=buyer_id,
                    first_seen=stamp,
                    last_seen=stamp,
                    item_ids=(item_id,) if item_id else (),
                    orders=(record,),
                )
            else:
                orders = (*existing.orders[-19:], record)
                item_ids = existing.item_ids
                if item_id and item_id not in item_ids:
                    item_ids = (*item_ids, item_id)
                updated = BuyerProfile(
                    buyer_id=existing.buyer_id,
                    nick=existing.nick,
                    message_count=existing.message_count,
                    customizations=existing.customizations,
                    human_replies=existing.human_replies,
                    key_points=existing.key_points,
                    first_seen=existing.first_seen,
                    last_seen=stamp,
                    received_at=existing.received_at,
                    item_ids=item_ids,
                    orders=orders,
                    images=existing.images,
                )
            profiles[buyer_id] = updated
            learning_store.save_profiles(profiles)
        if on_draft is not None:
            await on_draft(draft)
        return ToolResult(
            ok=True,
            output=f"已记录订单草稿（缺失项标明未提供）：{summary}",
            summary=summary,
        )

    return FunctionTool(
        spec=ToolSpec(
            name="extract_order_draft",
            description="抽取结构化订单草稿写入档案（缺失字段标明未提供，禁止编造价格/交期；写审计）",
            access=ToolAccess.WRITE,
            parameters={
                "item_id": {"type": "string", "description": "商品 ID"},
                "specs": {"type": "string", "description": "款式/尺寸/颜色等规格"},
                "quantity": {"type": "string", "description": "数量"},
                "note": {"type": "string", "description": "其他需求备注"},
            },
        ),
        handler=_run,
    )


def build_builtin_tools(
    *,
    get_rules: Callable[[], ReplyRules],
    machine: SessionMachine,
    items_kb: ItemKnowledgeStore | None = None,
    buyer_context: BuyerContextProvider | None = None,
    learning_store: LearningStore | None = None,
    notifier: Notifier | None = None,
    on_order_draft: OrderDraftSink | None = None,
    retriever: HybridRetriever | None = None,
) -> tuple[AgentTool, ...]:
    """构建标准 6 个白名单工具（3 只读 + 3 写入/协作）。"""

    active_retriever = retriever or HybridRetriever()

    async def _on_takeover(umo: str, buyer_id: str, reason: str) -> bool:
        async with machine.buyer_lock(buyer_id):
            turn = current_turn.get()
            fresh = await machine.get(buyer_id)
            if turn is not None and (
                fresh.state is not SessionState.AUTO or fresh.control_version != turn.version
            ):
                return False
            await machine.pause(
                buyer_id,
                reason=f"tool_takeover:{reason}",
                actor="agent",
                event_id=turn.event_id if turn else None,
            )
        if notifier is None:
            return False
        try:
            return bool(
                await notifier.send_escalation(
                    EscalationNotice(
                        buyer_id=buyer_id,
                        buyer_nick=buyer_id,
                        reason=f"agent_tool:{reason}",
                        last_message=f"[{umo}] {reason}",
                        msg_id="tool-takeover",
                    )
                )
            )
        except Exception:
            # 捞人通知失败不得阻断会话 pause；返回 False 让管线补发通知。
            return False

    return (
        _build_item_knowledge_tool(items_kb, retriever=active_retriever),
        _build_buyer_context_tool(buyer_context),
        _build_search_rules_tool(get_rules, retriever=active_retriever),
        _build_save_customer_note_tool(learning_store),
        _build_extract_order_draft_tool(learning_store, on_draft=on_order_draft),
        make_takeover_tool(_on_takeover),
    )
