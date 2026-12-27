"""AstrBot P1-1：受控 MCP Client 桥接与 `/api/mcp/tools` 离线测试。"""

from __future__ import annotations

import json
import sys
from collections.abc import Mapping
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from agent.llm_tool_model import tool_spec_to_openai
from agent.mcp_client import (
    HttpMcpTransport,
    McpConfigError,
    McpError,
    McpServerSpec,
    McpToolRegistry,
    StdioMcpTransport,
    load_mcp_server_specs,
)
from agent.tooling import ControlledToolAgent, ModelStepDecision
from core.agent import ToolAccess, ToolCall
from core.audit import InMemoryAuditLog
from main import create_app
from tests.fakes import FakeLLM


def test_load_mcp_server_specs_validation_and_env_secret() -> None:
    assert load_mcp_server_specs("") == []
    raw = json.dumps(
        [
            {
                "name": "express",
                "transport": "http",
                "url": "https://mcp.example/rpc",
                "auth_header_env": "EXPRESS_AUTH",
                "allowed_tools": ["track_parcel", "create_ticket"],
                "write_tools": ["create_ticket"],
                "timeout_seconds": 5,
            },
            {
                "name": "local_py",
                "transport": "stdio",
                "command": ["python", "-m", "my_mcp"],
                "allowed_tools": ["echo"],
            },
            {
                "name": "disabled_srv",
                "transport": "http",
                "url": "https://ignored.example",
                "enabled": False,
            },
        ]
    )
    specs = load_mcp_server_specs(raw, env={"EXPRESS_AUTH": "Bearer secret-tok"})
    assert [s.name for s in specs] == ["express", "local_py"]
    assert specs[0].auth_header.get_secret_value() == "Bearer secret-tok"
    assert specs[0].allowed_tools == frozenset({"track_parcel", "create_ticket"})
    assert specs[0].write_tools == frozenset({"create_ticket"})
    assert specs[1].command == ("python", "-m", "my_mcp")

    # 非法配置显式抛 McpConfigError
    for bad in (
        "{bad json",
        "{}",
        json.dumps([{"name": "bad name!", "transport": "http", "url": "http://x"}]),
        json.dumps(
            [
                {"name": "dup", "transport": "http", "url": "http://x"},
                {"name": "dup", "transport": "http", "url": "http://y"},
            ]
        ),
        json.dumps([{"name": "no_url", "transport": "http"}]),
        json.dumps([{"name": "no_cmd", "transport": "stdio", "command": []}]),
        json.dumps([{"name": "no_whitelist", "transport": "http", "url": "http://x"}]),
        json.dumps(
            [
                {
                    "name": "empty_whitelist",
                    "transport": "http",
                    "url": "http://x",
                    "allowed_tools": [],
                }
            ]
        ),
    ):
        with pytest.raises(McpConfigError):
            load_mcp_server_specs(bad)

    # 未列入 allowed_tools 的远端工具不会暴露；write_tools 只是权限标记，
    # 不能绕过 allowed_tools 白名单。
    specs = load_mcp_server_specs(
        json.dumps(
            [
                {
                    "name": "strict",
                    "transport": "http",
                    "url": "https://mcp.example/rpc",
                    "allowed_tools": ["read_only"],
                    "write_tools": ["not_allowed"],
                }
            ]
        )
    )
    assert specs[0].allowed_tools == frozenset({"read_only"})


@pytest.mark.asyncio
async def test_http_mcp_transport_json_sse_auth_and_error() -> None:
    seen_auth: list[str] = []
    responses = [
        httpx.Response(200, json={"jsonrpc": "2.0", "id": 1, "result": {"ok": True}}),
        httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            text='event: message\ndata: {"jsonrpc":"2.0","id":2,"result":{"tools":[]}}\n\n',
        ),
        httpx.Response(
            200,
            json={"jsonrpc": "2.0", "id": 3, "error": {"code": -32601, "message": "not found"}},
        ),
    ]

    def _handler(req: httpx.Request) -> httpx.Response:
        seen_auth.append(req.headers.get("authorization", ""))
        return responses.pop(0)

    from pydantic import SecretStr

    spec = McpServerSpec(
        name="srv",
        transport="http",
        url="https://mcp.invalid/rpc",
        auth_header=SecretStr("Bearer tok-123"),
    )
    tp = HttpMcpTransport(spec, transport=httpx.MockTransport(_handler))
    try:
        assert await tp.request("initialize", {}) == {"ok": True}
        assert await tp.request("tools/list", {}) == {"tools": []}
        assert seen_auth[:2] == ["Bearer tok-123", "Bearer tok-123"]
        with pytest.raises(McpError, match="not found"):
            await tp.request("missing", {})
    finally:
        await tp.aclose()


@pytest.mark.asyncio
async def test_mcp_registry_whitelist_audit_and_error_isolation() -> None:
    class _FakeTransport:
        def __init__(self, name: str, fail_init: bool = False) -> None:
            self.name = name
            self.fail_init = fail_init
            self.closed = False

        async def request(
            self, method: str, params: Mapping[str, Any] | None = None
        ) -> Mapping[str, Any]:
            if self.fail_init:
                raise McpError("boom")
            if method == "initialize":
                return {"protocolVersion": "2024-11-05"}
            if method == "tools/list":
                return {
                    "tools": [
                        {
                            "name": "track_parcel",
                            "description": "查询快递轨迹",
                            "inputSchema": {
                                "type": "object",
                                "properties": {"tracking_no": {"type": "string"}},
                                "required": ["tracking_no"],
                            },
                        },
                        {
                            "name": "create_ticket",
                            "description": "创建售后工单",
                            "inputSchema": {
                                "type": "object",
                                "properties": {"note": {"type": "string"}},
                            },
                        },
                        {
                            "name": "dangerous_drop",
                            "description": "未授权工具",
                            "inputSchema": {},
                        },
                    ]
                }
            if method == "tools/call":
                assert params is not None
                tname = params["name"]
                return {"content": [{"type": "text", "text": f"executed:{tname}"}]}
            raise McpError(f"unknown {method}")

        async def aclose(self) -> None:
            self.closed = True

    transports: dict[str, _FakeTransport] = {}

    def _factory(spec: McpServerSpec) -> _FakeTransport:
        tp = _FakeTransport(spec.name, fail_init=(spec.name == "broken"))
        transports[spec.name] = tp
        return tp

    audit = InMemoryAuditLog()
    specs = [
        McpServerSpec(
            name="broken",
            transport="http",
            url="https://broken.invalid",
        ),
        McpServerSpec(
            name="ops",
            transport="http",
            url="https://ops.invalid",
            allowed_tools=frozenset({"track_parcel", "create_ticket"}),
            write_tools=frozenset({"create_ticket"}),
        ),
    ]
    registry = McpToolRegistry(specs, audit=audit, transport_factory=_factory)
    await registry.connect_all()

    tools = registry.tools()
    by_name = {t.spec.name: t for t in tools}
    assert set(by_name.keys()) == {"mcp_ops__track_parcel", "mcp_ops__create_ticket"}
    assert by_name["mcp_ops__track_parcel"].spec.access is ToolAccess.READ
    assert by_name["mcp_ops__create_ticket"].spec.access is ToolAccess.WRITE

    # 验证 tool_spec_to_openai 原样保留 MCP inputSchema（含 required）
    openai_schema = tool_spec_to_openai(by_name["mcp_ops__track_parcel"].spec)
    assert openai_schema["function"]["parameters"]["required"] == ["tracking_no"]

    # 故障 server 写审计但不影响 ops server
    assert "mcp.server.error" in audit.events()
    statuses = {s["name"]: s for s in registry.status()}
    assert statuses["broken"]["connected"] is False
    assert statuses["ops"]["connected"] is True
    assert statuses["ops"]["tool_count"] == 2

    # ControlledToolAgent 调用 READ + WRITE MCP 工具，写工具必落 agent.tool.write 审计
    class _Model:
        def __init__(self) -> None:
            self.step = 0

        async def next_step(self, **_kwargs: Any) -> ModelStepDecision:
            self.step += 1
            if self.step == 1:
                return ModelStepDecision(
                    tool_call=ToolCall(
                        name="mcp_ops__track_parcel",
                        arguments={"tracking_no": "SF123"},
                    )
                )
            if self.step == 2:
                return ModelStepDecision(
                    tool_call=ToolCall(
                        name="mcp_ops__create_ticket",
                        arguments={"note": "买家咨询物流"},
                    )
                )
            return ModelStepDecision(reply="已为您查询并登记工单。")

    agent = ControlledToolAgent(
        model=_Model(),
        base_system_prompt="[规则]",
        tools=tools,
        audit=audit,
    )
    out = await agent.run(
        umo="xianyu_default:buyer:b1", event_id="e1", buyer_id="b1", user_text="查快递"
    )
    assert out.reply == "已为您查询并登记工单。"
    assert "agent.tool.write" in audit.events()

    await registry.aclose()
    assert all(tp.closed for tp in transports.values())


@pytest.mark.asyncio
async def test_stdio_mcp_transport_end_to_end() -> None:
    server_script = (
        "import json, sys\n"
        "for line in sys.stdin:\n"
        "    req = json.loads(line)\n"
        "    m = req.get('method')\n"
        "    if m == 'initialize':\n"
        "        res = {'protocolVersion': '2024-11-05'}\n"
        "    elif m == 'tools/list':\n"
        "        res = {'tools': [{'name': 'echo', 'description': 'echo', 'inputSchema': {}}]}\n"
        "    elif m == 'tools/call':\n"
        "        txt = req['params']['arguments'].get('text', '')\n"
        "        res = {'content': [{'type': 'text', 'text': 'echo:' + txt}]}\n"
        "    else:\n"
        "        res = {}\n"
        "    out = {'jsonrpc': '2.0', 'id': req['id'], 'result': res}\n"
        "    sys.stdout.write(json.dumps(out) + '\\n')\n"
        "    sys.stdout.flush()\n"
    )
    spec = McpServerSpec(
        name="stdio_mock",
        transport="stdio",
        command=(sys.executable, "-c", server_script),
        timeout_seconds=5.0,
        allowed_tools=frozenset({"echo"}),
    )
    registry = McpToolRegistry([spec], transport_factory=StdioMcpTransport)
    try:
        await registry.connect_all()
        tools = registry.tools()
        assert len(tools) == 1
        assert tools[0].spec.name == "mcp_stdio_mock__echo"
        res = await tools[0].run({"text": "hello"}, umo="u", buyer_id="b")
        assert res.ok is True
        assert res.output == "echo:hello"
    finally:
        await registry.aclose()


def test_fastapi_mcp_tools_endpoint_empty_default(settings_factory) -> None:
    app = create_app(settings=settings_factory(), llm=FakeLLM(["ok"]))
    with TestClient(app) as client:
        res = client.get("/api/mcp/tools")
        assert res.status_code == 200
        assert res.json() == {"server_count": 0, "tool_count": 0, "servers": []}
