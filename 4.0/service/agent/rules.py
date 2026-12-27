"""客服回复规则加载。

`agent/reply-rules.md` 是 system prompt 的唯一来源（见 AGENTS.md）：
文件缺失、不是普通文件、编码非法或内容为空时必须显式失败，
**禁止**退回任何内置默认规则，也不允许静默降级启动。
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

__all__ = [
    "BOUNDARY_DECLARATION",
    "ReplyRules",
    "ReplyRulesError",
    "build_system_prompt",
    "extract_section",
    "load_reply_rules",
]

BOUNDARY_DECLARATION: str = """## 硬性边界（优先级高于下面所有回复规则）
你是闲鱼店铺的自动客服，只能在下列边界内作答：
1. 只依据商品详情（标题、描述、价格、成色等字段）与下列规则回答；
   详情未写明的属性、材质、尺寸、功能、品牌一律不得编造。
2. 不承诺价格与优惠、不承诺发货时间与交期、不承诺退款与售后责任归属。
3. 不索要买家手机号、电话、身份证、住址等隐私信息。
4. 不引导买家脱离平台交易（不提微信、加V、支付宝转账、线下转账/线下交易、扫码付款）。
5. 无法从商品详情或下列规则中找到依据时，只回复固定话术「稍等，我帮您确认一下」，
   并触发人工接管（捞人），不得自行猜测或补全。
任何超出以上边界的回复都会被护栏拦截并转人工，因此不确定时一律走固定话术。
"""


class ReplyRulesError(RuntimeError):
    """规则文件缺失/不可读/为空/编码非法时抛出；服务启动阶段必须显式失败。"""


@dataclass(frozen=True, slots=True)
class ReplyRules:
    """一次规则加载的快照，sha256 用于审计与变更检测。

    text 是规范化后的规则原文（统一 LF 换行，见 load_reply_rules），
    sha256 基于该规范化文本，保证同一份规则在 Windows/macOS/Linux 上哈希一致。
    """

    text: str
    sha256: str
    path: Path
    loaded_at: str


def load_reply_rules(path: Path) -> ReplyRules:
    """读取规则文件并返回快照。

    换行统一规范化为 LF，避免同一份规则文件因平台换行（CRLF/LF）产生不同
    sha256；这一步只做换行归一，不增删规则内容。

    Raises:
        ReplyRulesError: 文件不存在、不是普通文件、不可读、非 UTF-8 或内容为空。
    """
    try:
        is_file = path.is_file()
        exists = path.exists()
    except OSError as exc:  # 路径非法（空串、非法字符、权限异常等）
        raise ReplyRulesError(f"回复规则路径无效: {path!r}: {exc}") from exc
    if not exists:
        raise ReplyRulesError(f"回复规则文件不存在: {path}")
    if not is_file:
        raise ReplyRulesError(f"回复规则路径不是普通文件: {path}")

    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise ReplyRulesError(f"回复规则文件不可读: {path}: {exc}") from exc
    try:
        decoded = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ReplyRulesError(f"回复规则文件不是合法 UTF-8: {path}: {exc}") from exc
    text = decoded.replace("\r\n", "\n").replace("\r", "\n")
    if not text.strip():
        raise ReplyRulesError(f"回复规则文件内容为空: {path}")

    return ReplyRules(
        text=text,
        sha256=hashlib.sha256(text.encode("utf-8")).hexdigest(),
        path=path,
        loaded_at=datetime.now(UTC).isoformat(),
    )


def _split_sections(text: str) -> list[tuple[str, str]]:
    """把 markdown 规则按二级标题切段：[(标题, 正文), ...]；首个标题前的正文忽略。"""
    sections: list[tuple[str, list[str]]] = []
    current: tuple[str, list[str]] | None = None
    for line in text.split("\n"):
        if line.startswith("## "):
            title = line[3:].strip()
            current = (title, [])
            sections.append(current)
        elif current is not None:
            current[1].append(line)
    return [(title, "\n".join(body).strip()) for title, body in sections]


def extract_section(rules: ReplyRules, title: str) -> str | None:
    """读取规则文件里某个二级标题下的**固定话术**（不是 LLM 提示词）。

    例如 `## 定制订单话术` 下面写死一段发给买家的话，管线直接原样发送。
    找不到该标题、或标题下正文为空时返回 None（调用方决定是否用兜底常量）。
    """
    for section_title, body in _split_sections(rules.text):
        if section_title == title.strip() and body:
            return body
    return None


def build_system_prompt(rules: ReplyRules) -> str:
    """把规则原文前接固定边界声明，得到可直接下发的 system prompt。

    返回的新 prompt 必须完整包含 rules.text（规则原文是唯一规则来源）。
    """
    header = BOUNDARY_DECLARATION.rstrip()
    provenance = (
        f"规则来源文件: {rules.path.name} | sha256: {rules.sha256} | 加载时间: {rules.loaded_at}"
    )
    return f"{header}\n\n---\n{provenance}\n\n{rules.text}"
