"""OpenAI 兼容 Chat Completions 客户端。

只走标准 HTTP（httpx），不引入厂商 SDK；重试交给 tenacity：
最多 3 次、指数退避 0.5s→2s，只重试网络错误与 5xx，4xx 立即失败。
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal, Protocol

import httpx
from pydantic import SecretStr
from tenacity import (
    AsyncRetrying,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

__all__ = [
    "ChatTurn",
    "HttpLLMClient",
    "LLMClient",
    "LLMError",
    "LLMToolsUnsupportedError",
    "RawToolCall",
    "ToolCapableLLMClient",
    "ToolCompletion",
    "format_turn_message",
]

_MAX_ATTEMPTS = 3
_RETRY_WAIT = wait_exponential(multiplier=0.5, max=2.0)
_TEMPERATURE = 0.3
_TOOLS_UNSUPPORTED_MARKERS = ("tool", "function", "not support", "unsupported")


class LLMError(RuntimeError):
    """LLM 调用失败：网络不可用、鉴权/请求错误、响应结构非法或内容为空。"""


class LLMToolsUnsupportedError(LLMError):
    """服务端不支持原生 `tools`/`function_calling`，供上层自动回退为 Prompt JSON 协议。"""


class _RetryableLLMError(LLMError):
    """可重试失败（网络错误 / 5xx）；4xx 与响应解析失败不在其列。"""


@dataclass(frozen=True, slots=True)
class ChatTurn:
    """对话历史中的一轮；system prompt 由 complete() 单独传入。"""

    role: Literal["user", "assistant"]
    content: str
    image_urls: tuple[str, ...] = ()


def format_turn_message(turn: ChatTurn) -> dict[str, Any]:
    """将 `ChatTurn` 转为 OpenAI Chat Completions 消息；带图时自动输出 Vision content 块。"""
    urls = tuple(u.strip() for u in turn.image_urls if u.strip())
    if not urls:
        return {"role": turn.role, "content": turn.content}
    blocks: list[dict[str, Any]] = [
        {"type": "text", "text": turn.content or "请查看买家发送的图片。"}
    ]
    for url in urls:
        blocks.append({"type": "image_url", "image_url": {"url": url}})
    return {"role": turn.role, "content": blocks}


@dataclass(frozen=True, slots=True)
class RawToolCall:
    """模型原生 `tool_calls` 项。"""

    call_id: str
    name: str
    arguments: Mapping[str, Any]


@dataclass(frozen=True, slots=True)
class ToolCompletion:
    """原生 `complete_with_tools` 返回结果：要么包含 tool_calls，要么包含文本 content。"""

    content: str | None = None
    tool_calls: tuple[RawToolCall, ...] = ()


class LLMClient(Protocol):
    """Agent 侧只依赖本协议，便于测试替换成 fake。"""

    async def complete(self, *, system: str, turns: Sequence[ChatTurn]) -> str:
        """基于 system prompt 与历史对话生成一条回复（已 strip）。"""
        ...


class ToolCapableLLMClient(Protocol):
    """支持原生 OpenAI `tools`/`tool_calls` 的扩展协议。"""

    async def complete_with_tools(
        self,
        *,
        system: str,
        messages: Sequence[Mapping[str, Any]],
        tools: Sequence[Mapping[str, Any]],
    ) -> ToolCompletion: ...


class HttpLLMClient:
    """POST `{base_url}/chat/completions`，Bearer 鉴权。"""

    def __init__(
        self,
        api_key: str | SecretStr,
        base_url: str,
        model: str,
        timeout: float = 30.0,
        transport: httpx.AsyncBaseTransport | None = None,
        extra_body: Mapping[str, Any] | None = None,
    ) -> None:
        if not base_url.strip():
            raise LLMError("LLM base_url 不能为空")
        if not model.strip():
            raise LLMError("LLM model 不能为空")
        secret = api_key if isinstance(api_key, SecretStr) else SecretStr(api_key)
        if not secret.get_secret_value().strip():
            raise LLMError("LLM api_key 不能为空")
        self._api_key = secret
        self._base_url = base_url.strip().rstrip("/")
        self._model = model.strip()
        # 厂商私有请求字段（如 DeepSeek 的 {"thinking": {"type": "disabled"}}）；
        # 只补充不覆盖核心字段，换厂商时由配置决定是否清空。
        self._extra_body: dict[str, Any] = dict(extra_body or {})
        self._client = httpx.AsyncClient(timeout=timeout, transport=transport)

    @property
    def endpoint(self) -> str:
        """规整后的请求地址；base_url 末尾斜杠不会产生 `//chat/completions`。"""
        return f"{self._base_url}/chat/completions"

    async def complete(self, *, system: str, turns: Sequence[ChatTurn]) -> str:
        """生成一条回复；失败时抛 LLMError（可重试情形已由 tenacity 处理）。"""
        if not system.strip():
            raise LLMError("system prompt 不能为空")

        messages: list[dict[str, Any]] = [{"role": "system", "content": system}]
        messages.extend(format_turn_message(turn) for turn in turns)
        payload: dict[str, Any] = {
            "model": self._model,
            "messages": messages,
            "temperature": _TEMPERATURE,
        }
        for key, value in self._extra_body.items():
            payload.setdefault(key, value)

        retrying = AsyncRetrying(
            stop=stop_after_attempt(_MAX_ATTEMPTS),
            wait=_RETRY_WAIT,
            retry=retry_if_exception_type(_RetryableLLMError),
            reraise=True,
        )
        async for attempt in retrying:
            with attempt:
                return await self._post_chat(payload)
        raise LLMError("LLM 重试次数耗尽")

    async def complete_with_tools(
        self,
        *,
        system: str,
        messages: Sequence[Mapping[str, Any]],
        tools: Sequence[Mapping[str, Any]],
    ) -> ToolCompletion:
        """使用原生 OpenAI `tools`/`tool_calls` 协议发起推理。"""
        if not system.strip():
            raise LLMError("system prompt 不能为空")

        full_messages: list[dict[str, Any]] = [{"role": "system", "content": system}]
        full_messages.extend(dict(msg) for msg in messages)
        payload: dict[str, Any] = {
            "model": self._model,
            "messages": full_messages,
            "temperature": _TEMPERATURE,
        }
        if tools:
            payload["tools"] = [dict(tool) for tool in tools]
            payload["tool_choice"] = "auto"
        for key, value in self._extra_body.items():
            payload.setdefault(key, value)

        retrying = AsyncRetrying(
            stop=stop_after_attempt(_MAX_ATTEMPTS),
            wait=_RETRY_WAIT,
            retry=retry_if_exception_type(_RetryableLLMError),
            reraise=True,
        )
        async for attempt in retrying:
            with attempt:
                return await self._post_chat_with_tools(payload)
        raise LLMError("LLM 重试次数耗尽")

    async def _post_chat_with_tools(self, payload: dict[str, Any]) -> ToolCompletion:
        headers = {"Authorization": f"Bearer {self._api_key.get_secret_value()}"}
        try:
            response = await self._client.post(self.endpoint, json=payload, headers=headers)
        except httpx.TransportError as exc:
            raise _RetryableLLMError(f"LLM 网络错误: {exc.__class__.__name__}") from exc

        status = response.status_code
        if 500 <= status < 600:
            raise _RetryableLLMError(f"LLM 服务端错误: HTTP {status}")
        if status in (400, 422):
            body_lower = response.text.lower()
            if any(marker in body_lower for marker in _TOOLS_UNSUPPORTED_MARKERS):
                raise LLMToolsUnsupportedError(
                    f"LLM 供应商不支持原生 tools 协议: HTTP {status}"
                )
        if status != 200:
            raise LLMError(f"LLM 请求失败: HTTP {status}")
        return _parse_tool_completion(response)

    async def _post_chat(self, payload: dict[str, Any]) -> str:
        headers = {"Authorization": f"Bearer {self._api_key.get_secret_value()}"}
        try:
            response = await self._client.post(self.endpoint, json=payload, headers=headers)
        except httpx.TransportError as exc:
            raise _RetryableLLMError(f"LLM 网络错误: {exc.__class__.__name__}") from exc

        status = response.status_code
        if 500 <= status < 600:
            raise _RetryableLLMError(f"LLM 服务端错误: HTTP {status}")
        if status != 200:
            raise LLMError(f"LLM 请求失败: HTTP {status}")
        return _parse_completion(response)

    async def aclose(self) -> None:
        """释放底层连接池；服务关闭时调用。"""
        await self._client.aclose()


def _parse_completion(response: httpx.Response) -> str:
    """解析 choices[0].message.content；结构不符或空内容一律 LLMError。"""
    try:
        data: object = response.json()
    except ValueError as exc:
        raise LLMError(f"LLM 响应不是合法 JSON: {exc}") from exc

    if not isinstance(data, dict):
        raise LLMError("LLM 响应结构非法: 顶层不是对象")
    choices = data.get("choices")
    if not isinstance(choices, list) or not choices:
        raise LLMError("LLM 响应结构非法: 缺少非空 choices")
    first = choices[0]
    if not isinstance(first, dict):
        raise LLMError("LLM 响应结构非法: choices[0] 不是对象")
    message = first.get("message")
    if not isinstance(message, dict):
        raise LLMError("LLM 响应结构非法: 缺少 message 对象")
    content = message.get("content")
    if not isinstance(content, str):
        raise LLMError("LLM 响应结构非法: content 不是字符串")
    text = content.strip()
    if not text:
        raise LLMError("LLM 返回内容为空")
    return text


def _parse_tool_completion(response: httpx.Response) -> ToolCompletion:
    """解析支持原生 `tool_calls` 的 Chat Completions 响应。"""
    try:
        data: object = response.json()
    except ValueError as exc:
        raise LLMError(f"LLM 响应不是合法 JSON: {exc}") from exc

    if not isinstance(data, dict):
        raise LLMError("LLM 响应结构非法: 顶层不是对象")
    choices = data.get("choices")
    if not isinstance(choices, list) or not choices:
        raise LLMError("LLM 响应结构非法: 缺少非空 choices")
    first = choices[0]
    if not isinstance(first, dict):
        raise LLMError("LLM 响应结构非法: choices[0] 不是对象")
    message = first.get("message")
    if not isinstance(message, dict):
        raise LLMError("LLM 响应结构非法: 缺少 message 对象")

    raw_calls = message.get("tool_calls")
    if isinstance(raw_calls, list) and raw_calls:
        parsed_calls: list[RawToolCall] = []
        for idx, item in enumerate(raw_calls, start=1):
            if not isinstance(item, dict):
                raise LLMError("LLM 响应结构非法: tool_calls 项不是对象")
            call_id = str(item.get("id") or f"call_{idx}").strip() or f"call_{idx}"
            fn = item.get("function")
            if not isinstance(fn, dict):
                raise LLMError("LLM 响应结构非法: tool_calls 缺少 function 对象")
            name = str(fn.get("name") or "").strip()
            if not name:
                raise LLMError("LLM 响应结构非法: tool_calls 缺少 function.name")
            raw_args = fn.get("arguments")
            if raw_args is None or (isinstance(raw_args, str) and not raw_args.strip()):
                args: dict[str, Any] = {}
            elif isinstance(raw_args, dict):
                args = dict(raw_args)
            elif isinstance(raw_args, str):
                try:
                    loaded: Any = json.loads(raw_args)
                except ValueError as exc:
                    raise LLMError(f"tool_calls.arguments 不是合法 JSON: {exc}") from exc
                if not isinstance(loaded, dict):
                    raise LLMError("tool_calls.arguments 必须是 JSON 对象")
                args = loaded
            else:
                raise LLMError("tool_calls.arguments 类型非法")
            parsed_calls.append(RawToolCall(call_id=call_id, name=name, arguments=args))
        content_raw = message.get("content")
        content_text = content_raw.strip() if isinstance(content_raw, str) else None
        return ToolCompletion(content=content_text or None, tool_calls=tuple(parsed_calls))

    content = message.get("content")
    if not isinstance(content, str):
        raise LLMError("LLM 响应结构非法: content 不是字符串")
    text = content.strip()
    if not text:
        raise LLMError("LLM 返回内容为空")
    return ToolCompletion(content=text, tool_calls=())
