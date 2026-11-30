"""OpenAI 兼容 Chat Completions 客户端。

只走标准 HTTP（httpx），不引入厂商 SDK；重试交给 tenacity：
最多 3 次、指数退避 0.5s→2s，只重试网络错误与 5xx，4xx 立即失败。
"""

from __future__ import annotations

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

__all__ = ["ChatTurn", "HttpLLMClient", "LLMClient", "LLMError"]

_MAX_ATTEMPTS = 3
_RETRY_WAIT = wait_exponential(multiplier=0.5, max=2.0)
_TEMPERATURE = 0.3


class LLMError(RuntimeError):
    """LLM 调用失败：网络不可用、鉴权/请求错误、响应结构非法或内容为空。"""


class _RetryableLLMError(LLMError):
    """可重试失败（网络错误 / 5xx）；4xx 与响应解析失败不在其列。"""


@dataclass(frozen=True, slots=True)
class ChatTurn:
    """对话历史中的一轮；system prompt 由 complete() 单独传入。"""

    role: Literal["user", "assistant"]
    content: str


class LLMClient(Protocol):
    """Agent 侧只依赖本协议，便于测试替换成 fake。"""

    async def complete(self, *, system: str, turns: Sequence[ChatTurn]) -> str:
        """基于 system prompt 与历史对话生成一条回复（已 strip）。"""
        ...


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

        messages: list[dict[str, str]] = [{"role": "system", "content": system}]
        messages.extend({"role": turn.role, "content": turn.content} for turn in turns)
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
