"""按 UMO 绑定的人设（Persona）注册表。

铁律：所有场景人设一律作为附加段叠加在 `agent/reply-rules.md` 底座 prompt 之后，
绝不替代或绕过公共客服红线与 `guard.py` 后置护栏。
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from config import ConfigError

__all__ = [
    "DEFAULT_PERSONAS",
    "PersonaConfigError",
    "PersonaRegistry",
    "PersonaSpec",
    "load_persona_specs",
]


class PersonaConfigError(ConfigError):
    """Persona 配置 JSON 非法。"""


@dataclass(frozen=True, slots=True)
class PersonaSpec:
    """单个人设定义，支持通过 `umo_prefixes` 按最长前缀匹配。"""

    persona_id: str
    name: str
    prompt_appendix: str = ""
    umo_prefixes: tuple[str, ...] = ()


DEFAULT_PERSONAS: tuple[PersonaSpec, ...] = (
    PersonaSpec(
        persona_id="default_support",
        name="默认闲鱼客服",
        prompt_appendix="",
        umo_prefixes=(),
    ),
    PersonaSpec(
        persona_id="internal_ops",
        name="内部运营群助手",
        prompt_appendix=(
            "## 场景人设：内部运营群助手\n"
            "你正在内部运营群协助同事排障与查询，直接给结论，不寒暄，不编造未知数据。"
        ),
        umo_prefixes=("qq_default:", "wecom_default:", "wechat_default:"),
    ),
)


def load_persona_specs(raw_json: str) -> list[PersonaSpec]:
    """解析并校验 `AGENT_PERSONAS_JSON`。空串返回 `[]`。"""
    text = raw_json.strip()
    if not text:
        return []
    try:
        data: object = json.loads(text)
    except ValueError as exc:
        raise PersonaConfigError(f"AGENT_PERSONAS_JSON 不是合法 JSON: {exc}") from exc
    if not isinstance(data, list):
        raise PersonaConfigError("AGENT_PERSONAS_JSON 必须是 JSON 数组")

    specs: list[PersonaSpec] = []
    seen: set[str] = set()
    for position, item in enumerate(data, start=1):
        if not isinstance(item, dict):
            raise PersonaConfigError(f"AGENT_PERSONAS_JSON 第 {position} 项必须是对象")
        pid = item.get("persona_id")
        if not isinstance(pid, str) or not pid.strip():
            raise PersonaConfigError(
                f"AGENT_PERSONAS_JSON 第 {position} 项缺少非空 persona_id"
            )
        pid_clean = pid.strip()
        if pid_clean in seen:
            raise PersonaConfigError(f"AGENT_PERSONAS_JSON persona_id 重复: {pid_clean}")
        seen.add(pid_clean)

        name = item.get("name")
        if not isinstance(name, str) or not name.strip():
            raise PersonaConfigError(f"AGENT_PERSONAS_JSON 第 {position} 项缺少非空 name")

        raw_appendix = item.get("prompt_appendix", "")
        if not isinstance(raw_appendix, str):
            raise PersonaConfigError(
                f"AGENT_PERSONAS_JSON 第 {position} 项 prompt_appendix 必须是字符串"
            )

        raw_prefixes = item.get("umo_prefixes", [])
        if not isinstance(raw_prefixes, list) or not all(
            isinstance(p, str) for p in raw_prefixes
        ):
            raise PersonaConfigError(
                f"AGENT_PERSONAS_JSON 第 {position} 项 umo_prefixes 必须是字符串数组"
            )
        prefixes = tuple(p.strip() for p in raw_prefixes if p.strip())
        specs.append(
            PersonaSpec(
                persona_id=pid_clean,
                name=name.strip(),
                prompt_appendix=raw_appendix.strip(),
                umo_prefixes=prefixes,
            )
        )
    return specs


class PersonaRegistry:
    """以内置人设为底、自定义人设可覆盖/追加的按 UMO 路由注册表。"""

    def __init__(self, custom_specs: Sequence[PersonaSpec] = ()) -> None:
        merged: dict[str, PersonaSpec] = {p.persona_id: p for p in DEFAULT_PERSONAS}
        for spec in custom_specs:
            merged[spec.persona_id] = spec
        self._specs = list(merged.values())

    def resolve(self, umo: str) -> PersonaSpec:
        """按最长 `umo_prefix` 命中；未命中时回退至默认人设。"""
        best: PersonaSpec | None = None
        best_len = -1
        for spec in self._specs:
            for prefix in spec.umo_prefixes:
                if umo.startswith(prefix) and len(prefix) >= best_len:
                    best = spec
                    best_len = len(prefix)
        if best is not None:
            return best
        for spec in self._specs:
            if not spec.umo_prefixes:
                return spec
        return DEFAULT_PERSONAS[0]

    def compose_system_prompt(self, base_prompt: str, *, umo: str) -> str:
        """将命中的人设附加段拼在公共底座 prompt 之后。"""
        persona = self.resolve(umo)
        appendix = persona.prompt_appendix.strip()
        if not appendix:
            return base_prompt
        return f"{base_prompt}\n\n{appendix}"

    def list_personas(self) -> list[dict[str, Any]]:
        return [
            {
                "persona_id": spec.persona_id,
                "name": spec.name,
                "umo_prefixes": list(spec.umo_prefixes),
                "has_appendix": bool(spec.prompt_appendix.strip()),
            }
            for spec in self._specs
        ]
