#!/usr/bin/env python
"""多 API 连通性自检：一条命令看清每个供应商 key 通不通、快不快。

在 ``service/`` 目录下运行::

    uv run python scripts/llm_check.py                 # 测全部供应商
    uv run python scripts/llm_check.py --provider qwen # 只测一家（不存在则退出 2）
    uv run python scripts/llm_check.py --timeout 8     # 单家超时（秒，默认 15）
    uv run python scripts/llm_check.py --json          # 机器可读输出

硬性约束：

- 每个供应商只发一次极小的真实请求，记录可用性 / 延迟 / 回复前 20 字 / 失败摘要（≤120 字）；
- **任何输出都不打印 api_key**（连前几位也不打），只显示“key 已配置”；
- 退出码：``0`` 全部可用，``1`` 有失败，``2`` 参数或配置错误。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
import time
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

# 直接 `python scripts/llm_check.py` 运行时，sys.path[0] 是 scripts/，
# 需要把 service/ 补进来才能 import agent / config。
_SERVICE_ROOT = Path(__file__).resolve().parents[1]
if str(_SERVICE_ROOT) not in sys.path:
    sys.path.insert(0, str(_SERVICE_ROOT))

# ruff: noqa: E402  —— 上面的 sys.path 引导必须先于这些 import 执行
from agent.llm import ChatTurn, HttpLLMClient, LLMError
from agent.providers import ProviderSpec, load_provider_specs
from config import ConfigError, Settings

_PROBE_SYSTEM = "你是连通性探针"
_PROBE_USER = "回复 OK 两个字符即可"
_PREVIEW_CHARS = 20
_ERROR_CHARS = 120
_DEFAULT_TIMEOUT = 15.0
# 只看 HTTP 状态码本身，避免请求 ID 里的数字误伤
_AUTH_STATUS = re.compile(r"\b(?:401|403)\b")
_TIMEOUT_MARKERS = ("timeout", "timed out", "超时")

_EXIT_OK = 0
_EXIT_FAILED = 1
_EXIT_USAGE = 2


@dataclass(frozen=True, slots=True)
class CheckResult:
    """一家供应商的自检结果；字段与 ``--json`` 输出一一对应。"""

    name: str
    model: str
    ok: bool
    latency_ms: int | None
    reply_preview: str
    error: str | None


def _squash(text: str) -> str:
    """把任意文本压成单行（空白折叠），用于回复预览与错误摘要。"""
    return " ".join(text.split())


def _truncate(text: str, limit: int) -> str:
    """截断到不超过 ``limit`` 个字符；被截断时以省略号收尾。"""
    if len(text) <= limit:
        return text
    if limit <= 1:
        return text[:limit]
    return text[: limit - 1] + "…"


def _classify_error(exc: BaseException) -> str:
    """失败归类：401/403 → 鉴权失败，超时 → 超时，其它 → 原始单行摘要。"""
    # LLMError 的 str 已是给人看的摘要；非预期异常才补上类型名便于排查
    raw = _squash(str(exc) if isinstance(exc, LLMError) else f"{type(exc).__name__}: {exc}")
    if _AUTH_STATUS.search(raw) is not None:
        return "鉴权失败（key 无效或无权限）"
    folded = raw.casefold()
    if any(marker in folded for marker in _TIMEOUT_MARKERS):
        return "超时"
    return _truncate(raw, _ERROR_CHARS)


async def _check_one(spec: ProviderSpec, *, timeout_seconds: float) -> CheckResult:
    """对一家供应商发一次极小请求；无论成败都 ``aclose()`` 释放连接。"""
    client: HttpLLMClient | None = None
    started = time.perf_counter()
    try:
        client = HttpLLMClient(
            api_key=spec.api_key,
            base_url=spec.base_url,
            model=spec.model,
            timeout=timeout_seconds,
            extra_body=spec.extra_body,
        )
        reply = await client.complete(
            system=_PROBE_SYSTEM,
            turns=[ChatTurn(role="user", content=_PROBE_USER)],
        )
    except LLMError as exc:
        return CheckResult(
            name=spec.name,
            model=spec.model,
            ok=False,
            latency_ms=None,
            reply_preview="",
            error=_classify_error(exc),
        )
    finally:
        if client is not None:
            await client.aclose()

    latency_ms = int((time.perf_counter() - started) * 1000)
    return CheckResult(
        name=spec.name,
        model=spec.model,
        ok=True,
        latency_ms=latency_ms,
        reply_preview=_squash(reply)[:_PREVIEW_CHARS],
        error=None,
    )


async def _check_all(
    specs: Sequence[ProviderSpec], *, timeout_seconds: float
) -> list[CheckResult]:
    """逐家测试（顺序执行，延迟数字不受并发干扰）。"""
    results: list[CheckResult] = []
    for spec in specs:
        results.append(await _check_one(spec, timeout_seconds=timeout_seconds))
    return results


def _display_width(text: str) -> int:
    """终端显示宽度：中日韩全角字符按 2 列算，对齐中文表格。"""
    return sum(2 if unicodedata.east_asian_width(char) in {"W", "F"} else 1 for char in text)


def _pad(text: str, width: int) -> str:
    return text + " " * max(0, width - _display_width(text))


def _format_table(results: Sequence[CheckResult]) -> str:
    """人类可读表格：供应商 / 模型 / 状态 / 延迟 / 备注。"""
    headers = ("供应商", "模型", "状态", "延迟", "备注")
    rows: list[tuple[str, str, str, str, str]] = []
    for result in results:
        if result.ok:
            status = "可用"
            latency = f"{result.latency_ms} ms" if result.latency_ms is not None else "-"
            note = "key 已配置"
            if result.reply_preview:
                note = f"{note}；回复: {result.reply_preview}"
        else:
            status = "失败"
            latency = "-"
            note = result.error or "未知错误"
        rows.append((result.name, result.model, status, latency, note))

    widths = [
        max(_display_width(row[index]) for row in (headers, *rows))
        for index in range(len(headers))
    ]
    lines = [
        "  ".join(_pad(cell, widths[index]) for index, cell in enumerate(headers)).rstrip(),
        "  ".join("-" * width for width in widths),
    ]
    lines.extend(
        "  ".join(_pad(cell, widths[index]) for index, cell in enumerate(row)).rstrip()
        for row in rows
    )
    return "\n".join(lines)


def _format_json(results: Sequence[CheckResult]) -> str:
    """结构化输出：每项含 name / model / ok / latency_ms / reply_preview / error。"""
    payload = [
        {
            "name": result.name,
            "model": result.model,
            "ok": result.ok,
            "latency_ms": result.latency_ms,
            "reply_preview": result.reply_preview,
            "error": result.error,
        }
        for result in results
    ]
    return json.dumps(payload, ensure_ascii=False, indent=2)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="llm_check",
        description="多 API 连通性自检：每个供应商发一次极小请求，报告可用性、延迟与错误。",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "示例:\n"
            "  uv run python scripts/llm_check.py                  # 测全部供应商\n"
            "  uv run python scripts/llm_check.py --provider qwen  # 只测一家\n"
            "  uv run python scripts/llm_check.py --json           # 机器可读输出\n"
            "\n退出码: 0 全部可用 / 1 有失败 / 2 参数或配置错误\n"
        ),
    )
    parser.add_argument(
        "--provider",
        default=None,
        help="只测指定名字的供应商（其余跳过；名字不存在则退出 2）",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=_DEFAULT_TIMEOUT,
        help=f"单家请求超时秒数（默认 {_DEFAULT_TIMEOUT:g}）",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="输出结构化 JSON（字段: name/model/ok/latency_ms/reply_preview/error）",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    timeout = float(args.timeout)
    if timeout <= 0:
        print("参数错误: --timeout 必须是正数", file=sys.stderr)
        return _EXIT_USAGE

    try:
        specs = load_provider_specs(Settings())
    except (ConfigError, ValueError) as exc:
        print(f"自检无法开始（配置缺失或非法）: {_squash(str(exc))}", file=sys.stderr)
        print(
            "提示: 在 service/.env 配置 LLM_API_KEY（单供应商）"
            "或 LLM_PROVIDERS_JSON + 各家 key（多供应商）后重试。",
            file=sys.stderr,
        )
        return _EXIT_USAGE

    provider = str(args.provider).strip() if args.provider is not None else ""
    if provider:
        selected = [spec for spec in specs if spec.name == provider]
        if not selected:
            available = ", ".join(spec.name for spec in specs)
            print(f"未知供应商: {provider}（可用: {available}）", file=sys.stderr)
            return _EXIT_USAGE
        specs = selected

    results = asyncio.run(_check_all(specs, timeout_seconds=timeout))

    if args.json:
        print(_format_json(results))
    else:
        failed = [result for result in results if not result.ok]
        print(
            f"共 {len(results)} 家供应商: {len(results) - len(failed)} 可用 / {len(failed)} 失败"
            "（不会打印 api key）"
        )
        print(_format_table(results))

    return _EXIT_OK if all(result.ok for result in results) else _EXIT_FAILED


if __name__ == "__main__":
    raise SystemExit(main())