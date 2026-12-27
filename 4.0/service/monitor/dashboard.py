"""鱼小铺看板抓取（P3，`@experimental`）：只读、独立进程、失败不影响主链路。

边界（AGENTS.md §5.6 / §6）：
- 看板数据为二期只读能力，**不驱动任何自动决策**；
- 抓取在独立进程里跑（Playwright 同步 API），失败/超时只返回错误，不影响后端主进程；
- 数值一律标注来源为「抓取值」，不冒充闲鱼官方 API；
- 登录态只从系统钥匙串取，Cookie 不写日志、不进返回值。

Playwright 是可选依赖（`uv sync --extra dashboard`）。打包版优先使用系统已安装的
Edge / Chrome（`channel="msedge"` / `"chrome"`），找不到再回退 Playwright 自带 Chromium。
"""

from __future__ import annotations

import asyncio
import multiprocessing
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

#: 页面正文最多回传的字符数（避免把整页 HTML/长文本塞进接口响应）。
TEXT_EXCERPT_LIMIT = 1200

#: 指标行：`销售额：¥1234.56` / `订单数 12` 之类的常见形态。
_METRIC_RE = re.compile(
    r"(?P<label>销售额|成交额|支付金额|订单数|订单量|访客数|浏览量|曝光量|支付转化率|"
    r"待发货|待处理|退款金额|退款订单|收藏数|加购数|商品数)"
    r"[\s:：]*[¥￥]?\s*(?P<value>\d[\d,]*(?:\.\d+)?\s*%?)"
)

_SOURCE_NOTE = "抓取值（只读，非闲鱼官方 API 数据）"


@dataclass(frozen=True, slots=True)
class DashboardMetric:
    label: str
    value: str


@dataclass(frozen=True, slots=True)
class DashboardSnapshot:
    """一次看板抓取的结果；`ok=False` 时 error 为可读原因。"""

    ok: bool
    source: str = "scraped"
    url: str = ""
    title: str = ""
    fetched_at: str = ""
    metrics: tuple[DashboardMetric, ...] = ()
    text_excerpt: str = ""
    note: str = _SOURCE_NOTE
    error: str | None = None


def _now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def extract_metrics(text: str) -> tuple[DashboardMetric, ...]:
    """从页面可见文本里按常见中文指标名提取数值；没有命中返回空元组。"""
    seen: set[str] = set()
    metrics: list[DashboardMetric] = []
    for match in _METRIC_RE.finditer(text):
        label = match.group("label")
        if label in seen:
            continue
        seen.add(label)
        metrics.append(DashboardMetric(label=label, value=match.group("value").strip()))
    return tuple(metrics)


def _error_snapshot(url: str, error: str) -> DashboardSnapshot:
    return DashboardSnapshot(
        ok=False, url=url, fetched_at=_now_iso(), error=error, note=_SOURCE_NOTE
    )


def _cookie_pairs(cookie_header: str) -> list[tuple[str, str]]:
    pairs: list[tuple[str, str]] = []
    for segment in cookie_header.split(";"):
        name, sep, value = segment.strip().partition("=")
        if sep and name.strip() and value.strip():
            pairs.append((name.strip(), value.strip()))
    return pairs


def _launch_browser(playwright: Any, *, headless: bool) -> Any:
    """优先系统 Edge/Chrome，最后回退 Playwright Chromium。"""
    chromium = playwright.chromium
    last_error: Exception | None = None
    for channel in ("msedge", "chrome", None):
        kwargs: dict[str, object] = {"headless": headless}
        if channel is not None:
            kwargs["channel"] = channel
        try:
            return chromium.launch(**kwargs)
        except Exception as exc:  # 没装该浏览器就试下一个
            last_error = exc
    raise RuntimeError(f"无法启动浏览器：{last_error}")


def _worker_scrape(
    url: str,
    timeout_ms: int,
    headless: bool,
    cookie_header: str,
    result_queue: multiprocessing.Queue[dict[str, object]],
) -> None:
    """独立子进程入口：只做一次抓取，结果通过队列回传。"""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        result_queue.put(
            {"ok": False, "error": "未安装 Playwright（先执行 uv sync --extra dashboard）"}
        )
        return

    try:
        with sync_playwright() as playwright:
            browser = _launch_browser(playwright, headless=headless)
            try:
                context = browser.new_context()
                pairs = _cookie_pairs(cookie_header)
                if pairs:
                    from urllib.parse import urlparse

                    host = urlparse(url).hostname or ""
                    if host:
                        context.add_cookies(
                            [
                                {
                                    "name": name,
                                    "value": value,
                                    "domain": host,
                                    "path": "/",
                                }
                                for name, value in pairs
                            ]
                        )
                page = context.new_page()
                page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
                page.wait_for_timeout(1500)
                title = page.title()
                text = page.inner_text("body")[:TEXT_EXCERPT_LIMIT]
                result_queue.put(
                    {
                        "ok": True,
                        "title": title,
                        "text_excerpt": text,
                        "url": page.url,
                    }
                )
            finally:
                browser.close()
    except Exception as exc:  # 抓取失败只返回可读原因，不向上抛
        result_queue.put({"ok": False, "error": f"抓取失败：{type(exc).__name__}"})


def _run_scrape_process(
    url: str,
    *,
    timeout_seconds: float,
    headless: bool,
    cookie_header: str,
) -> dict[str, object]:
    """启动独立子进程执行抓取并等待结果；超时/异常返回 error。"""
    context = multiprocessing.get_context("spawn")
    queue: multiprocessing.Queue[dict[str, object]] = context.Queue()
    process = context.Process(
        target=_worker_scrape,
        args=(url, max(int(timeout_seconds * 1000), 1000), headless, cookie_header, queue),
        daemon=True,
    )
    process.start()
    try:
        result = queue.get(timeout=max(timeout_seconds, 1.0) + 5.0)
    except Exception:
        return {"ok": False, "error": "看板抓取超时"}
    finally:
        process.join(timeout=2.0)
        if process.is_alive():
            process.terminate()
            process.join(timeout=2.0)
    return result if isinstance(result, dict) else {"ok": False, "error": "看板抓取返回异常"}


ScrapeRunner = Callable[[str, float, bool, str], dict[str, object]]


async def scrape_dashboard(
    url: str,
    *,
    cookie_header: str = "",
    timeout_seconds: float = 45.0,
    headless: bool = True,
    runner: ScrapeRunner | None = None,
) -> DashboardSnapshot:
    """抓取看板页面；`runner` 可注入假实现用于测试。"""
    target = url.strip()
    if not target:
        return _error_snapshot("", "未配置看板地址（DASHBOARD_URL）")
    run = runner or (
        lambda target_url, timeout, headless_flag, cookie: _run_scrape_process(
            target_url,
            timeout_seconds=timeout,
            headless=headless_flag,
            cookie_header=cookie,
        )
    )
    try:
        raw = await asyncio.to_thread(run, target, timeout_seconds, headless, cookie_header)
    except Exception as exc:  # 子进程/浏览器异常都转成可读结果
        return _error_snapshot(target, f"抓取失败：{type(exc).__name__}")
    if not raw.get("ok"):
        error = raw.get("error")
        return _error_snapshot(target, str(error) if error else "看板抓取失败")
    text = str(raw.get("text_excerpt") or "")
    return DashboardSnapshot(
        ok=True,
        url=str(raw.get("url") or target),
        title=str(raw.get("title") or ""),
        fetched_at=_now_iso(),
        metrics=extract_metrics(text),
        text_excerpt=text[:TEXT_EXCERPT_LIMIT],
        note=_SOURCE_NOTE,
    )


__all__ = [
    "TEXT_EXCERPT_LIMIT",
    "DashboardMetric",
    "DashboardSnapshot",
    "ScrapeRunner",
    "extract_metrics",
    "scrape_dashboard",
]
