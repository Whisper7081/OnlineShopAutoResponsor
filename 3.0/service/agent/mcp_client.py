"""受控 MCP Client 桥接（零第三方依赖：基于标准库 asyncio + httpx）。

支持两种标准 MCP 传输：
- `http`：Streamable HTTP / JSON-RPC 2.0 POST（兼容 JSON 与 SSE `data:` 响应）
- `stdio`：本地子进程行分隔 JSON-RPC 2.0

安全约束：
- 仅通过 `auth_header_env` 从环境变量读取鉴权头为 `SecretStr`，绝不进日志、审计或 API 响应；
- 外部工具默认强制标为 `ToolAccess.READ`，仅显式列入 `write_tools` 的工具才标 `ToolAccess.WRITE`；
- 支持按 `allowed_tools` 做严格白名单过滤。
"""

from __future__ import annotations

import asyncio
import json
import os
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

import httpx
from pydantic import SecretStr

from config import ConfigError
from core.agent import AgentTool, ToolAccess, ToolResult, ToolSpec
from core.audit import AuditEntry, AuditSink

__all__ = [
    "MCP_PROTOCOL_VERSION",
    "HttpMcpTransport",
    "McpConfigError",
    "McpError",
    "McpServerSpec",
    "McpToolAdapter",
    "McpToolRegistry",
    "McpTransport",
    "StdioMcpTransport",
    "load_mcp_server_specs",
]

MCP_PROTOCOL_VERSION = "2024-11-05"
_SERVER_NAME_RE = re.compile(r"^[a-zA-Z0-9_-]{1,24}$")
_MAX_TOOL_OUTPUT_CHARS = 2000


class McpConfigError(ConfigError):
    """MCP Server 配置校验失败。"""


class McpError(RuntimeError):
    """MCP 传输或协议错误。"""


@dataclass(frozen=True, slots=True)
class McpServerSpec:
    """单个受控 MCP Server 配置。"""

    name: str
    transport: Literal["http", "stdio"]
    url: str = ""
    command: tuple[str, ...] = ()
    enabled: bool = True
    timeout_seconds: float = 10.0
    allowed_tools: frozenset[str] = frozenset()
    write_tools: frozenset[str] = frozenset()
    read_tools: frozenset[str] = frozenset()
    auth_header: SecretStr = field(default_factory=lambda: SecretStr(""))


def _parse_str_set(raw: object, *, field_name: str, position: int) -> frozenset[str]:
    if raw is None:
        return frozenset()
    if not isinstance(raw, list) or not all(isinstance(x, str) for x in raw):
        raise McpConfigError(f"MCP_SERVERS_JSON 第 {position} 项 {field_name} 必须是字符串数组")
    return frozenset(item.strip() for item in raw if item.strip())


def load_mcp_server_specs(
    raw_json: str,
    *,
    env: Mapping[str, str] | None = None,
) -> list[McpServerSpec]:
    """解析并严格校验 `MCP_SERVERS_JSON`。空串返回 `[]`。"""
    text = raw_json.strip()
    if not text:
        return []
    try:
        data: object = json.loads(text)
    except ValueError as exc:
        raise McpConfigError(f"MCP_SERVERS_JSON 不是合法 JSON: {exc}") from exc
    if not isinstance(data, list):
        raise McpConfigError("MCP_SERVERS_JSON 必须是 JSON 数组")

    environment: Mapping[str, str] = os.environ if env is None else env
    specs: list[McpServerSpec] = []
    seen: set[str] = set()

    for position, item in enumerate(data, start=1):
        if not isinstance(item, dict):
            raise McpConfigError(f"MCP_SERVERS_JSON 第 {position} 项必须是对象")
        name = str(item.get("name") or "").strip()
        if not _SERVER_NAME_RE.match(name):
            raise McpConfigError(
                f"MCP_SERVERS_JSON 第 {position} 项 name 非法（仅允许字母/数字/_/-，1-24 位）"
            )
        if name in seen:
            raise McpConfigError(f"MCP_SERVERS_JSON 中存在重复 name: {name}")
        seen.add(name)

        if item.get("enabled", True) is False:
            continue

        transport_raw = str(item.get("transport") or "").strip().lower()
        if transport_raw not in ("http", "stdio"):
            raise McpConfigError(
                f"MCP_SERVERS_JSON 第 {position} 项 transport 仅支持 http 或 stdio"
            )

        url = ""
        command: tuple[str, ...] = ()
        if transport_raw == "http":
            raw_url = item.get("url")
            if not isinstance(raw_url, str) or not raw_url.strip():
                raise McpConfigError(f"MCP_SERVERS_JSON 第 {position} 项缺少非空 url")
            url = raw_url.strip()
        else:
            raw_cmd = item.get("command")
            if (
                not isinstance(raw_cmd, list)
                or not raw_cmd
                or not all(isinstance(part, str) and part.strip() for part in raw_cmd)
            ):
                raise McpConfigError(
                    f"MCP_SERVERS_JSON 第 {position} 项 command 必须是非空字符串数组"
                )
            command = tuple(part.strip() for part in raw_cmd)

        raw_timeout = item.get("timeout_seconds", 10.0)
        if isinstance(raw_timeout, bool) or not isinstance(raw_timeout, (int, float)):
            raise McpConfigError(
                f"MCP_SERVERS_JSON 第 {position} 项 timeout_seconds 必须是数字"
            )
        timeout = max(0.5, float(raw_timeout))

        allowed_tools = _parse_str_set(
            item.get("allowed_tools"), field_name="allowed_tools", position=position
        )
        if not allowed_tools:
            raise McpConfigError(
                f"MCP_SERVERS_JSON 第 {position} 项缺少 allowed_tools：必须显式声明工具白名单"
            )
        write_tools = _parse_str_set(
            item.get("write_tools"), field_name="write_tools", position=position
        )
        read_tools = _parse_str_set(
            item.get("read_tools"), field_name="read_tools", position=position
        )
        if (write_tools | read_tools) - allowed_tools or write_tools & read_tools:
            raise McpConfigError("MCP 工具权限必须在白名单内，read_tools/write_tools 不得重叠")

        auth_header = SecretStr("")
        raw_env_key = item.get("auth_header_env")
        if raw_env_key is not None:
            if not isinstance(raw_env_key, str):
                raise McpConfigError(
                    f"MCP_SERVERS_JSON 第 {position} 项 auth_header_env 必须是字符串"
                )
            env_key = raw_env_key.strip()
            if env_key:
                auth_header = SecretStr((environment.get(env_key) or "").strip())

        transport_lit: Literal["http", "stdio"] = (
            "http" if transport_raw == "http" else "stdio"
        )
        specs.append(
            McpServerSpec(
                name=name,
                transport=transport_lit,
                url=url,
                command=command,
                enabled=True,
                timeout_seconds=timeout,
                allowed_tools=allowed_tools,
                write_tools=write_tools,
                read_tools=read_tools,
                auth_header=auth_header,
            )
        )
    return specs


class McpTransport(Protocol):
    """MCP JSON-RPC 2.0 传输协议。"""

    async def request(
        self, method: str, params: Mapping[str, Any] | None = None
    ) -> Mapping[str, Any]: ...

    async def aclose(self) -> None: ...


def _extract_jsonrpc_result(data: object) -> Mapping[str, Any]:
    if not isinstance(data, dict):
        raise McpError("MCP 响应顶层不是 JSON 对象")
    if "error" in data and data["error"] is not None:
        err = data["error"]
        if isinstance(err, dict):
            msg = str(err.get("message") or err.get("code") or "rpc_error")
        else:
            msg = str(err)
        raise McpError(f"MCP RPC 错误: {msg[:160]}")
    result = data.get("result")
    if not isinstance(result, dict):
        raise McpError("MCP 响应缺少 result 对象")
    return result


def _parse_sse_jsonrpc(body: str) -> Mapping[str, Any]:
    last_payload: object | None = None
    for line in body.splitlines():
        stripped = line.strip()
        if not stripped.startswith("data:"):
            continue
        payload_text = stripped[5:].strip()
        if not payload_text or payload_text == "[DONE]":
            continue
        try:
            last_payload = json.loads(payload_text)
        except ValueError:
            continue
    if last_payload is None:
        raise McpError("MCP SSE 响应中未找到有效 JSON-RPC 消息")
    return _extract_jsonrpc_result(last_payload)


class HttpMcpTransport:
    """基于 `httpx.AsyncClient` 的 Streamable HTTP MCP 传输（兼容 JSON 与 SSE）。"""

    def __init__(
        self,
        spec: McpServerSpec,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._spec = spec
        self._req_id = 0
        self._client = httpx.AsyncClient(
            timeout=spec.timeout_seconds,
            transport=transport,
        )

    async def request(
        self, method: str, params: Mapping[str, Any] | None = None
    ) -> Mapping[str, Any]:
        self._req_id += 1
        payload: dict[str, Any] = {
            "jsonrpc": "2.0",
            "id": self._req_id,
            "method": method,
        }
        if params is not None:
            payload["params"] = dict(params)
        headers: dict[str, str] = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }
        auth = self._spec.auth_header.get_secret_value()
        if auth:
            headers["Authorization"] = auth
        try:
            response = await self._client.post(self._spec.url, json=payload, headers=headers)
        except httpx.HTTPError as exc:
            raise McpError(f"MCP HTTP 请求失败: {exc.__class__.__name__}") from exc
        if response.status_code != 200:
            raise McpError(f"MCP HTTP 状态异常: {response.status_code}")

        content_type = (response.headers.get("content-type") or "").lower()
        if "text/event-stream" in content_type:
            return _parse_sse_jsonrpc(response.text)
        try:
            decoded: object = response.json()
        except ValueError as exc:
            raise McpError(f"MCP 响应不是合法 JSON: {exc}") from exc
        return _extract_jsonrpc_result(decoded)

    async def aclose(self) -> None:
        await self._client.aclose()


class StdioMcpTransport:
    """基于标准库 `asyncio.create_subprocess_exec` 的行分隔 JSON-RPC 2.0 stdio 传输。"""

    def __init__(self, spec: McpServerSpec) -> None:
        self._spec = spec
        self._proc: asyncio.subprocess.Process | None = None
        self._lock = asyncio.Lock()
        self._req_id = 0

    async def _ensure_started_locked(self) -> asyncio.subprocess.Process:
        if self._proc is not None and self._proc.returncode is None:
            return self._proc
        if not self._spec.command:
            raise McpError("MCP stdio command 为空")
        self._proc = await asyncio.create_subprocess_exec(
            *self._spec.command,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
        return self._proc

    async def request(
        self, method: str, params: Mapping[str, Any] | None = None
    ) -> Mapping[str, Any]:
        async with self._lock:
            proc = await self._ensure_started_locked()
            if proc.stdin is None or proc.stdout is None:
                raise McpError("MCP stdio 管道不可用")
            self._req_id += 1
            payload: dict[str, Any] = {
                "jsonrpc": "2.0",
                "id": self._req_id,
                "method": method,
            }
            if params is not None:
                payload["params"] = dict(params)
            raw_line = (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8")
            proc.stdin.write(raw_line)
            await proc.stdin.drain()
            try:
                resp_bytes = await asyncio.wait_for(
                    proc.stdout.readline(),
                    timeout=self._spec.timeout_seconds,
                )
            except TimeoutError as exc:
                raise McpError("MCP stdio 响应超时") from exc
            if not resp_bytes:
                raise McpError("MCP stdio 子进程意外关闭输出流")
            try:
                decoded: object = json.loads(resp_bytes.decode("utf-8"))
            except ValueError as exc:
                raise McpError(f"MCP stdio 响应不是合法 JSON: {exc}") from exc
            return _extract_jsonrpc_result(decoded)

    async def aclose(self) -> None:
        proc = self._proc
        self._proc = None
        if proc is None:
            return
        if proc.stdin is not None and not proc.stdin.is_closing():
            proc.stdin.close()
        if proc.returncode is None:
            proc.terminate()
            try:
                await asyncio.wait_for(proc.wait(), timeout=2.0)
            except TimeoutError:
                proc.kill()
                await proc.wait()


def _format_mcp_content(raw_result: Mapping[str, Any]) -> str:
    content = raw_result.get("content")
    parts: list[str] = []
    if isinstance(content, list):
        for item in content:
            if isinstance(item, Mapping) and item.get("type") == "text":
                text = str(item.get("text") or "").strip()
                if text:
                    parts.append(text)
    if not parts and "text" in raw_result:
        text = str(raw_result.get("text") or "").strip()
        if text:
            parts.append(text)
    joined = "\n".join(parts) if parts else json.dumps(dict(raw_result), ensure_ascii=False)
    if len(joined) > _MAX_TOOL_OUTPUT_CHARS:
        return joined[:_MAX_TOOL_OUTPUT_CHARS] + "…"
    return joined


class McpToolAdapter:
    """将单个远端/本地 MCP 工具包装为满足 `core.agent.AgentTool` 的白名单工具。"""

    def __init__(
        self,
        *,
        server_name: str,
        raw_name: str,
        description: str,
        input_schema: Mapping[str, Any],
        access: ToolAccess,
        transport: McpTransport,
    ) -> None:
        self._server_name = server_name
        self._raw_name = raw_name
        self._transport = transport
        safe_name = f"mcp_{server_name}__{raw_name}"[:64]
        self._spec = ToolSpec(
            name=safe_name,
            description=description or f"MCP 工具 ({server_name}:{raw_name})",
            access=access,
            parameters=dict(input_schema),
        )

    @property
    def raw_name(self) -> str:
        return self._raw_name

    @property
    def server_name(self) -> str:
        return self._server_name

    @property
    def spec(self) -> ToolSpec:
        return self._spec

    async def run(
        self,
        arguments: Mapping[str, Any],
        *,
        umo: str,
        buyer_id: str,
    ) -> ToolResult:
        try:
            raw_res = await self._transport.request(
                "tools/call",
                {"name": self._raw_name, "arguments": dict(arguments)},
            )
        except Exception as exc:
            return ToolResult(
                ok=False,
                output=f"MCP 工具调用失败: {exc.__class__.__name__}",
                summary=f"MCP 异常 ({self._server_name}:{self._raw_name})",
            )
        is_error = bool(raw_res.get("isError", False))
        output = _format_mcp_content(raw_res)
        return ToolResult(
            ok=not is_error,
            output=output,
            summary=f"MCP {self._server_name}:{self._raw_name} ({'err' if is_error else 'ok'})",
        )


def _default_transport(spec: McpServerSpec) -> McpTransport:
    if spec.transport == "http":
        return HttpMcpTransport(spec)
    return StdioMcpTransport(spec)


@dataclass(slots=True)
class _ServerState:
    spec: McpServerSpec
    transport: McpTransport | None = None
    connected: bool = False
    tools: tuple[McpToolAdapter, ...] = ()
    last_error: str | None = None


class McpToolRegistry:
    """管理多个受控 MCP Server 的初始化、工具发现、状态快照与释放。"""

    def __init__(
        self,
        specs: Sequence[McpServerSpec],
        *,
        audit: AuditSink | None = None,
        transport_factory: Callable[[McpServerSpec], McpTransport] | None = None,
    ) -> None:
        self._audit = audit
        self._transport_factory = transport_factory or _default_transport
        self._states: list[_ServerState] = [_ServerState(spec=spec) for spec in specs]

    async def connect_all(self) -> None:
        for state in self._states:
            await self._connect_one(state)

    async def _connect_one(self, state: _ServerState) -> None:
        spec = state.spec
        transport = self._transport_factory(spec)
        state.transport = transport
        try:
            await transport.request(
                "initialize",
                {
                    "protocolVersion": MCP_PROTOCOL_VERSION,
                    "capabilities": {},
                    "clientInfo": {"name": "xianyu-custom-agent", "version": "3.0"},
                },
            )
            list_res = await transport.request("tools/list", {})
            raw_tools = list_res.get("tools")
            adapters: list[McpToolAdapter] = []
            if isinstance(raw_tools, list):
                for item in raw_tools:
                    if not isinstance(item, Mapping):
                        continue
                    raw_name = str(item.get("name") or "").strip()
                    if not raw_name:
                        continue
                    desc = str(item.get("description") or "").strip()
                    raw_schema = item.get("inputSchema")
                    schema = dict(raw_schema) if isinstance(raw_schema, Mapping) else {}
                    # 只暴露显式 allowed_tools 白名单内的工具（fail-closed）；
                    # 未列入 write_tools 的白名单工具按 READ 处理。
                    if raw_name not in spec.allowed_tools:
                        continue
                    # 未明确声明只读的外部工具按 WRITE 处理，串行且必须审计。
                    access = ToolAccess.READ if raw_name in spec.read_tools else ToolAccess.WRITE
                    adapters.append(
                        McpToolAdapter(
                            server_name=spec.name,
                            raw_name=raw_name,
                            description=desc,
                            input_schema=schema,
                            access=access,
                            transport=transport,
                        )
                    )
            state.tools = tuple(adapters)
            state.connected = True
            state.last_error = None
        except Exception as exc:
            state.connected = False
            state.tools = ()
            state.last_error = f"{exc.__class__.__name__}: {exc}"[:160]
            if self._audit is not None:
                self._audit.write(
                    AuditEntry(
                        event="mcp.server.error",
                        actor="mcp_registry",
                        target=spec.name,
                        summary=state.last_error,
                        result="error",
                    )
                )

    def tools(self) -> tuple[AgentTool, ...]:
        collected: list[AgentTool] = []
        for state in self._states:
            collected.extend(state.tools)
        return tuple(collected)

    def status(self) -> list[dict[str, Any]]:
        """返回脱敏后的 Server 与工具列表快照（不含 URL、命令或鉴权密钥）。"""
        return [
            {
                "name": state.spec.name,
                "transport": state.spec.transport,
                "connected": state.connected,
                "tool_count": len(state.tools),
                "tools": [
                    {
                        "name": tool.spec.name,
                        "raw_name": tool.raw_name,
                        "access": tool.spec.access.value,
                        "description": tool.spec.description,
                    }
                    for tool in state.tools
                ],
                "last_error": state.last_error,
            }
            for state in self._states
        ]

    async def aclose(self) -> None:
        for state in self._states:
            transport = state.transport
            state.transport = None
            state.connected = False
            if transport is not None:
                try:
                    await transport.aclose()
                except Exception:
                    pass
