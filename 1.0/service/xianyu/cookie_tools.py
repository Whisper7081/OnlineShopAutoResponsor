"""闲鱼 Cookie 解析、校验与脱敏工具。

设计约束（见 AGENTS.md 与 docs/xianyu-setup.md）：

- 纯函数、无 IO，便于单测；不读环境变量、不碰钥匙串；
- 任何日志/终端回显都必须经过 :func:`mask_cookie_string`，禁止打印完整 Cookie；
- :func:`validate_xianyu_cookies` 的报错消息只提「缺了哪个键」，绝不含任何 Cookie 值。

pyxianyu 需要的 Cookie 形态是 ``"k=v; k=v"`` 字符串，且至少包含 ``unb``（登录用户 ID）
与 ``_m_h5_tk``（mtop 签名 token）。
"""

from __future__ import annotations

from collections.abc import Mapping

from pyxianyu.utils.xianyu_utils import generate_device_id

#: pyxianyu 登录/签名所必需的最小 Cookie 键集合。
REQUIRED_COOKIE_KEYS: tuple[str, ...] = ("unb", "_m_h5_tk")

_SEGMENT_SEPARATOR = ";"
# pyxianyu 的 trans_cookies 按 "; "（分号+空格）切分，拼回去必须带空格，否则键名会被污染。
_COOKIE_JOIN_SEPARATOR = "; "
_KEY_VALUE_SEPARATOR = "="
_COOKIE_HEADER_PREFIX = "cookie:"
_MASK_SUFFIX = "***"


class CookieParseError(ValueError):
    """Cookie 字符串无法解析，或缺少闲鱼登录所必需的键。"""


def parse_cookie_string(raw: str) -> dict[str, str]:
    """把浏览器里的 Cookie 请求头原文解析成字典。

    - 兼容 ``k=v; k=v``，也容忍换行（LF/CRLF 都视作分隔符）与首尾空白；
    - 容忍 ``Cookie: `` 头名前缀（DevTools 里连头名一起复制是常见误操作）；
    - 重复键后者覆盖前者（与浏览器 Cookie 头语义一致）；
    - 值内部允许出现 ``=``（只在第一个 ``=`` 处切分）；
    - 空串、没有任何 ``k=v``、或出现非 ``k=v`` 片段 → :class:`CookieParseError`。

    报错信息不包含任何 Cookie 值（只提片段序号），避免把秘密写进日志。
    """
    normalized = raw.replace("\r\n", "\n").replace("\r", "\n").replace("\n", _SEGMENT_SEPARATOR)
    stripped = normalized.strip()
    if not stripped:
        raise CookieParseError("Cookie 为空：请粘贴完整的 Cookie 请求头原文。")
    if stripped.lower().startswith(_COOKIE_HEADER_PREFIX):
        normalized = stripped[len(_COOKIE_HEADER_PREFIX) :]

    cookies: dict[str, str] = {}
    for index, segment in enumerate(normalized.split(_SEGMENT_SEPARATOR), start=1):
        piece = segment.strip()
        if not piece:
            continue
        key, separator, value = piece.partition(_KEY_VALUE_SEPARATOR)
        if not separator:
            raise CookieParseError(
                f"Cookie 第 {index} 段不含 '='，无法解析为 k=v。"
                "请复制完整 Cookie 请求头（不要只复制一个值）。"
            )
        name = key.strip()
        if not name:
            raise CookieParseError(
                f"Cookie 第 {index} 段缺少键名（形如 '=value'），请检查粘贴内容。"
            )
        cookies[name] = value.strip()

    if not cookies:
        raise CookieParseError("Cookie 为空：没有解析到任何 k=v 片段。")
    return cookies


def validate_xianyu_cookies(cookies: Mapping[str, str]) -> None:
    """校验是否存在 pyxianyu 登录所必需的键；缺失即抛 :class:`CookieParseError`。

    消息里只出现键名，不会出现任何键值。
    """
    missing = [name for name in REQUIRED_COOKIE_KEYS if not cookies.get(name, "").strip()]
    if not missing:
        return
    raise CookieParseError(
        "Cookie 缺少闲鱼登录必需字段：" + "、".join(missing) + "。"
        "请先在浏览器登录 www.goofish.com，再从任意请求的 Cookie 请求头复制完整内容。"
    )


def mask_cookie_string(raw: str, *, keep: int = 4) -> str:
    """生成可用于日志/终端的脱敏回显。

    规则：

    - 每个值最多露出前 ``keep`` 个字符，其余统一替换为 ``***``；
    - 当值本身不比 ``keep`` 长时一个字符也不露（否则等于泄露整值）；
    - 附上每个值与原串的长度，便于排查「是否粘贴完整」；
    - 原串解析失败时只报长度，不输出任何原文内容。
    """
    try:
        cookies = parse_cookie_string(raw)
    except CookieParseError:
        return f"<无法解析的 Cookie，原文 {len(raw)} 字符>"
    if not cookies:
        return f"<空 Cookie，原文 {len(raw)} 字符>"
    items = ", ".join(
        f"{name}={_mask_value(value, keep)}({len(value)}字符)"
        for name, value in cookies.items()
    )
    return f"[脱敏] {items}（共 {len(cookies)} 项，原文 {len(raw)} 字符）"


def cookie_string_for_pyxianyu(cookies: Mapping[str, str]) -> str:
    """把字典还原成 pyxianyu 需要的 ``"k=v; k=v"`` 字符串（保持插入顺序）。"""
    return _COOKIE_JOIN_SEPARATOR.join(f"{name}={value}" for name, value in cookies.items())


def device_id_for(cookies: Mapping[str, str]) -> str:
    """按 pyxianyu 的规则生成设备标识：``<随机 uuid>-<unb>``。

    ``unb`` 为空/缺失时抛 :class:`CookieParseError`（pyxianyu 的 ``XianyuLive``
    也会因缺 ``unb`` 直接失败，这里提前给出可读报错）。
    注意：pyxianyu 的 ``generate_device_id`` 每次都用 ``uuid4``，因此同一 unb
    得到的随机前缀不同、``-<unb>`` 后缀稳定；需要跨进程固定 device_id 时
    应由调用方自行持久化，别依赖本函数的随机前缀。
    """
    unb = cookies.get("unb", "").strip()
    if not unb:
        raise CookieParseError("Cookie 缺少 'unb'（登录用户 ID），无法生成设备标识。")
    device_id: str = generate_device_id(unb)
    return device_id


def _mask_value(value: str, keep: int) -> str:
    """值脱敏：短值不露任何字符，长值只露前 ``keep`` 位。"""
    if keep <= 0 or len(value) <= keep:
        return _MASK_SUFFIX
    return f"{value[:keep]}{_MASK_SUFFIX}"
