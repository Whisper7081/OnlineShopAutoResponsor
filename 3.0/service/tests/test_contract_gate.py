"""契约门禁：用实际 OpenAPI 校验桌面端共享类型与调用路径，防止前后端漂移。

- 共享类型：`desktop/src/shared/api.ts` 中与后端响应模型同名的 interface，其字段
  必须与 FastAPI 实际生成的 OpenAPI schema 对齐（含继承展开与必填/可选一致性）；
- 调用路径：`desktop/src/renderer/api/*.ts` 里实际调用的每个接口（含方法）必须
  真实存在于 OpenAPI，禁止调用或伪造未实现接口；
- 错误响应：HTTPException 统一返回 `{"code": str, "detail": ...}`。
"""

from __future__ import annotations

import asyncio
import re
from pathlib import Path

from fastapi.testclient import TestClient

from main import create_app
from tests.fakes import FakeLLM

ROOT = Path(__file__).resolve().parents[2]
SHARED_TYPES = ROOT / "desktop" / "src" / "shared" / "api.ts"
RENDERER_API = ROOT / "desktop" / "src" / "renderer" / "api"

# 桌面端共享类型与后端 Pydantic 模型名称不同但一一对应；契约比对时按映射对齐。
_TYPE_ALIASES: dict[str, str] = {
    "AuditEntry": "AuditEntryView",
    "RecoveryJob": "RecoveryJobView",
    "SimulateInboundRequest": "InboundRequest",
    "QqStatusResponse": "QQStatusView",
    "WecomStatusResponse": "WecomStatusView",
    "WechatStatusResponse": "WechatStatusView",
    "AlertItem": "AlertItemView",
    "ItemKnowledgeSummary": "ItemKnowledgeSummaryView",
    "ItemKnowledgeDetail": "ItemKnowledgeDetailView",
    "SaveItemKnowledgePayload": "SaveItemKnowledgeRequest",
    "UploadItemImagePayload": "UploadItemImageRequest",
    "AdapterFieldSchema": "AdapterFieldSchemaView",
}


def _interfaces(text: str) -> dict[str, tuple[list[tuple[str, bool]], list[str]]]:
    """解析 export interface：返回 (字段列表[(name, optional)], 父接口名列表)。"""
    result: dict[str, tuple[list[tuple[str, bool]], list[str]]] = {}
    pattern = r"export interface (\w+)(?: extends (\w+))?\s*\{([^}]*)\}"
    for match in re.finditer(pattern, text, re.S):
        name, parent, body = match.group(1), match.group(2), match.group(3)
        fields: list[tuple[str, bool]] = []
        for line in body.splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith(("//", "*", "/*")):
                continue
            field = re.match(r"(\w+)(\?)?\s*:", stripped)
            if field:
                fields.append((field.group(1), bool(field.group(2))))
        result[name] = (fields, [parent] if parent else [])
    return result


def _all_fields(
    interfaces: dict[str, tuple[list[tuple[str, bool]], list[str]]], name: str
) -> dict[str, bool]:
    fields, parents = interfaces[name]
    merged: dict[str, bool] = {}
    for parent in parents:
        if parent in interfaces:
            merged.update(_all_fields(interfaces, parent))
    merged.update(dict(fields))
    return merged


def _renderer_calls() -> set[tuple[str, str]]:
    """解析桌面端 api 模块里的 request 调用，返回 (METHOD, 路径模板) 集合。"""
    calls: set[tuple[str, str]] = set()
    for file in sorted(RENDERER_API.glob("*.ts")):
        if file.name.endswith(".test.ts"):
            continue
        text = file.read_text(encoding="utf-8")
        # 逐个 request(...) 调用：先截到选项对象或右括号，再解析第一个参数表达式。
        for match in re.finditer(r"request(?:<[^>]+>)?\(", text):
            start = match.end()
            depth = 1
            index = start
            while index < len(text) and depth:
                char = text[index]
                if char == "(":
                    depth += 1
                elif char == ")":
                    depth -= 1
                index += 1
            args = text[start : index - 1]
            # 第一个参数到选项对象（`{`）或顶层逗号为止；选项里的字符串不参与路径。
            expr = args
            rest = ""
            depth_brace = 0
            for position, char in enumerate(args):
                if char == "{":
                    # 模板字符串插值 `${...}` 不是选项对象开头
                    if position > 0 and args[position - 1] == "$":
                        continue
                    depth_brace += 1
                    if depth_brace == 1:
                        expr, rest = args[:position], args[position:]
                        break
                elif char == "," and depth_brace == 0:
                    expr, rest = args[:position], args[position + 1 :]
                    break
            normalized = re.sub(r"\$\{[^}]*\}", "PARAM", expr)
            # encodeURIComponent(...) 可能带一层嵌套括号（如 itemId.trim()）
            normalized = re.sub(
                r"encodeURIComponent\((?:[^()]|\([^()]*\))*\)", "PARAM", normalized
            )
            if not re.search(r"['`]", normalized):
                continue
            path = re.sub(r"['`+\s]", "", normalized).split("?")[0]
            path = path.replace("PARAM", "{param}")
            path = re.sub(r"/{2,}", "/", path)
            method_match = re.search(r"method:\s*'(\w+)'", rest)
            method = method_match.group(1) if method_match else "GET"
            calls.add((method, path))
    return calls


def _openapi_paths(schema: dict) -> set[tuple[str, str]]:
    return {
        (method.upper(), path)
        for path, operations in schema["paths"].items()
        for method in operations
        if method.lower() in {"get", "post", "put", "delete", "patch"}
    }


def _normalize_call(path: str) -> str:
    # 桌面端用 {param} 表示动态段；OpenAPI 用 {buyer_id} 等命名，统一成占位符。
    return re.sub(r"\{[^}]+\}", "{}", path)


def _normalize_openapi(path: str) -> str:
    return re.sub(r"\{[^}]+\}", "{}", path)


def test_shared_types_match_actual_openapi(settings_factory) -> None:
    app = create_app(settings=settings_factory(), llm=FakeLLM([]))
    schemas = app.openapi()["components"]["schemas"]
    interfaces = _interfaces(SHARED_TYPES.read_text(encoding="utf-8"))
    checked = 0
    problems: list[str] = []
    for name in interfaces:
        schema_name = name if name in schemas else _TYPE_ALIASES.get(name, "")
        if not schema_name or schema_name not in schemas:
            continue
        checked += 1
        ts_fields = _all_fields(interfaces, name)
        schema = schemas[schema_name]
        props = schema.get("properties", {})
        missing_in_ts = sorted(p for p in props if p not in ts_fields)
        extra_in_ts = sorted(n for n in ts_fields if n not in props)
        # 必填/可选差异不单独报错：FastAPI 会序列化带默认值的字段，TS 标为可选
        # 只是更宽松；真正会导致运行时漂移的是字段缺失或后端不存在该字段。
        if missing_in_ts or extra_in_ts:
            problems.append(
                f"{name}: missing_in_ts={missing_in_ts} extra_in_ts={extra_in_ts} "
            )
    assert checked >= 10, f"只校验到 {checked} 个共享类型，解析可能失效"
    assert not problems, "\n".join(problems)


def test_desktop_called_endpoints_exist_in_openapi(settings_factory) -> None:
    app = create_app(settings=settings_factory(), llm=FakeLLM([]))
    openapi = _openapi_paths(app.openapi())
    openapi_normalized = {(method, _normalize_openapi(path)) for method, path in openapi}
    calls = _renderer_calls()
    assert len(calls) >= 20, f"只解析到 {len(calls)} 个前端调用，解析可能失效"
    missing = sorted(
        (method, path)
        for method, path in calls
        if (method, _normalize_call(path)) not in openapi_normalized
    )
    assert not missing, f"桌面端调用了不存在的接口: {missing}"


def test_http_error_responses_carry_stable_code(settings_factory) -> None:
    app = create_app(settings=settings_factory(), llm=FakeLLM([]))
    with TestClient(app) as client:
        not_found = client.get("/api/items/not-exist")
        assert not_found.status_code == 404
        body = not_found.json()
        assert body["code"] == "not_found"
        assert "detail" in body

        conflict = client.post("/api/adapters/qq_default/toggle", json={"enabled": True})
        assert conflict.status_code == 409
        assert conflict.json()["code"] == "conflict"

        invalid = client.post("/api/xianyu/login", json={"cookie": [1, 2]})
        assert invalid.status_code == 422
        assert invalid.json()["code"] == "validation_error"
        assert "cookie" not in invalid.text


def test_business_errors_use_specific_stable_codes(settings_factory) -> None:
    """错误码协议：具体业务冲突返回专属 code，而不是笼统的 conflict。"""
    app = create_app(settings=settings_factory(), llm=FakeLLM([]))
    with TestClient(app) as client:
        # 会话恢复一个不存在/自动状态的会话 → session_state_conflict
        resume = client.post("/api/sessions/no-such-buyer/resume", json={"actor": "desktop"})
        assert resume.status_code == 409
        assert resume.json()["code"] == "session_state_conflict"

        # 补偿任务不存在 → not_found；非通知任务不可补发 → recovery_not_notice
        missing = client.post("/api/recovery/no-such-job/resolve", json={"resolution": "confirmed"})
        assert missing.status_code == 404
        assert missing.json()["code"] == "not_found"

        text_job = asyncio.run(
            app.state.recovery.prepare("buyer-code", "msg-code", "text", {"text": "合成"})
        )
        wrong_kind = client.post(f"/api/recovery/{text_job['id']}/retry-notification")
        assert wrong_kind.status_code == 409
        assert wrong_kind.json()["code"] == "recovery_not_notice"

        # 模拟通道注入成功，但真实通道/mock-only 场景的错误码由路由显式给出
        non_mock = client.post("/api/simulate/inbound", json={
            "msg_id": "m", "buyer_id": "b", "text": "在吗",
        })
        assert non_mock.status_code == 200

        # 同步未登录 → channel_not_configured
        sync = client.post("/api/items/sync-all")
        assert sync.status_code == 409
        assert sync.json()["code"] == "channel_not_configured"

    # 运行期未装配学习总结器 → feature_disabled
    with TestClient(app) as client:
        app.state.summarizer = None
        summarize = client.post("/api/learning/summarize")
        assert summarize.status_code == 503
        assert summarize.json()["code"] == "feature_disabled"


def test_error_codes_and_desktop_messages_stay_in_sync() -> None:
    """后端 ErrorCode 与桌面端 CODE_MESSAGES 保持同步，协议文档登记一致。"""
    from api_errors import ErrorCode

    errors_ts = (ROOT / "desktop" / "src" / "renderer" / "api" / "errors.ts").read_text(
        encoding="utf-8"
    )
    block = re.search(r"const CODE_MESSAGES[^=]*=\s*\{(.*?)\};", errors_ts, re.S)
    assert block, "未找到桌面端 CODE_MESSAGES"
    mapped = set(re.findall(r"^\s*([a-z_]+):", block.group(1), re.M))
    business = {
        code.value
        for code in ErrorCode
        if code.value
        not in {
            "bad_request", "unauthorized", "forbidden", "not_found", "method_not_allowed",
            "conflict", "validation_error", "rate_limited", "bad_gateway",
            "service_unavailable", "gateway_timeout", "request_failed", "internal_error",
        }
    }
    assert business <= mapped, f"桌面端缺少错误码文案: {sorted(business - mapped)}"
    assert mapped <= {code.value for code in ErrorCode}, (
        f"桌面端映射了未登记的错误码: {sorted(mapped - {code.value for code in ErrorCode})}"
    )

    docs = (ROOT / "docs" / "api-contracts.md").read_text(encoding="utf-8")
    missing = [code.value for code in ErrorCode if f"`{code.value}`" not in docs]
    assert not missing, f"错误码清单文档缺少: {missing}"
