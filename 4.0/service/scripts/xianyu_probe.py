#!/usr/bin/env python
"""只读探测闲鱼推送和在售商品结构。输出只含字段名、类型、数量与解析命中情况。"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

_SERVICE_ROOT = Path(__file__).resolve().parents[1]
if str(_SERVICE_ROOT) not in sys.path:
    sys.path.insert(0, str(_SERVICE_ROOT))

# ruff: noqa: E402
from xianyu.credentials import default_secret_store
from xianyu.pyxianyu_channel import (
    PyxianyuChannel,
    _obj,
    _payloads,
    _try_base64_json,
    bounded_items,
    decode_push,
    map_item_payload,
    seller_cards,
)


def shape(value: object, depth: int = 0) -> object:
    if depth < 10:
        if isinstance(value, Mapping):
            return {
                str(k)
                if re.fullmatch(r"[a-zA-Z_][a-zA-Z_0-9-]{0,48}|[0-9]{1,3}", str(k))
                else "<key>": shape(v, depth + 1)
                for k, v in value.items()
            }
        if isinstance(value, list):
            return [shape(v, depth + 1) for v in value[:2]]
    return type(value).__name__


class Probe(PyxianyuChannel):
    def __init__(self, limit: int) -> None:
        super().__init__(secret_store=default_secret_store())
        self.limit = limit
        self.records: list[dict[str, object]] = []
        self.done = asyncio.Event()

    async def _on_push(self, message: Any, websocket: Any) -> None:
        for raw in _payloads(message):
            if self.done.is_set():
                return
            parsed = decode_push(raw) if raw else None
            rich = _obj(_obj(_obj(_obj(raw).get("1")).get("6")).get("3")).get("5")
            if isinstance(rich, str):
                rich = _obj(rich) or _try_base64_json(rich)
            self.records.append(
                {
                    "payload": shape(raw),
                    "richContent": shape(rich),
                    "parsed": bool(parsed),
                    "hasItemId": bool(parsed and parsed.item_id),
                    "hasMessageId": bool(parsed and parsed.message_id),
                }
            )
            print(f"已接收 {len(self.records)}/{self.limit} 条推送")
            if len(self.records) >= self.limit:
                self.done.set()

    async def inspect_items(self) -> dict[str, object]:
        async with self._http_lock:
            response = await asyncio.to_thread(bounded_items, self._apis, self._my_id)
            cards = seller_cards(response)
            result: dict[str, object] = {"response": shape(response), "mapped": len(cards)}
            if cards and self._apis:
                iid = cards[0].item_id
                detail = await asyncio.to_thread(self._apis.get_item_info, iid)
                result.update(
                    detail=shape(detail), detailMapped=bool(map_item_payload(iid, detail))
                )
            return result


async def run(args: argparse.Namespace) -> int:
    probe = Probe(args.limit)
    output: dict[str, object] = {
        "generatedAt": datetime.now(UTC).isoformat(),
        "messages": probe.records,
    }
    code = 0
    try:
        await probe.connect()
        if not probe.configured:
            print("请先在桌面端扫码登录，并检查 pyxianyu 是否可用。")
            return 1
        async with asyncio.timeout(args.timeout or None):
            await probe.wait_ready()
            if args.items:
                output["items"] = await probe.inspect_items()
                print("已探测商品列表及可用的首条详情")
            await probe.done.wait()
    except TimeoutError:
        print(probe.last_error or "等待超时，保留已取得的结构。")
        code = 1
    finally:
        await probe.close()
        if probe.records or "items" in output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(
                json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
    return code


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=3)
    parser.add_argument("--timeout", type=float, default=180)
    parser.add_argument("--output", type=Path, default=_SERVICE_ROOT / "data" / "xianyu-probe.json")
    parser.add_argument("--items", action="store_true", help="同时探测商品列表和首条详情")
    args = parser.parse_args(argv)
    if args.limit < 1 or args.timeout < 0:
        parser.error("要求 limit >= 1，timeout >= 0")
    try:
        return asyncio.run(run(args))
    except Exception as exc:
        print(f"探测失败（{type(exc).__name__}），请检查登录态、网络与输出权限。")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
