"""测试公共基座。

注意：不在这里覆盖真实 `agent/reply-rules.md`，测试一律用 tmp_path 造规则文件，
只有显式需要真实规则的用例才读仓库里的那份。
"""

from __future__ import annotations

import getpass
import os
import tempfile
from collections.abc import Callable
from pathlib import Path

import pytest

# main.py 在导入期会构造全局 app；测试进程默认关闭本地 API 鉴权，
# 鉴权专项测试通过显式 Settings(local_api_auth_enabled=True) 覆盖。
os.environ["LOCAL_API_AUTH_ENABLED"] = "false"

from config import PROJECT_ROOT, Settings
from core.audit import InMemoryAuditLog
from session.machine import SessionMachine
from session.store import InMemorySessionStore
from xianyu.mock import MockXianyuChannel
from xianyu.protocol import ItemInfo

#: 测试用本地 API token；需要真实鉴权的测试显式打开 local_api_auth_enabled。
TEST_API_TOKEN = "test-local-api-token"

# ---------------------------------------------------------------------------
# DSH Windows 沙箱 workaround（仅测试进程生效）
#
# 现象：沙箱下用 POSIX mode 0o700 创建的目录，创建者本人再读也会 WinError 5；
# 而 pytest 的 tmp_path / basetemp / cache 目录一律以 0o700 创建，导致所有
# 使用 tmp_path 的用例在 fixture setup 阶段就 PermissionError。
# Windows 上 mode 位除只读位外不参与 ACL，因此把 0o700 放宽为 0o777 对真实
# 开发机没有任何行为影响，只是绕开沙箱限制。
# ---------------------------------------------------------------------------
if os.name == "nt":
    _real_mkdir = os.mkdir

    def _sandbox_safe_mkdir(path: str | os.PathLike[str], mode: int = 0o777) -> None:
        _real_mkdir(path, 0o777 if mode == 0o700 else mode)

    os.mkdir = _sandbox_safe_mkdir  # type: ignore[assignment]


def _usable_temp_root(root: Path) -> bool:
    """判断系统 temp 下 pytest 的根目录能否正常创建/枚举（沙箱下可能被拒）。"""
    try:
        root.mkdir(parents=True, exist_ok=True)
        probe = root / ".dsh-temp-probe"
        probe.mkdir(exist_ok=True)
        os.listdir(probe)
        os.listdir(root)
    except OSError:
        return False
    return True


def _ensure_writable_temp_root() -> None:
    """系统 temp 不可用时，把 pytest 临时根重定向到仓库内目录。

    只在默认根真正不可写时生效，普通开发机行为不变。
    """
    default_root = Path(tempfile.gettempdir()) / f"pytest-of-{getpass.getuser()}"
    if _usable_temp_root(default_root):
        return
    local = Path(__file__).resolve().parents[1] / ".pytest-tmproot"
    local.mkdir(parents=True, exist_ok=True)
    tempfile.tempdir = str(local)


_ensure_writable_temp_root()

RULES_PATH = PROJECT_ROOT / "agent" / "reply-rules.md"
SAMPLE_RULES = """## 角色
你是网店客服，只依据商品详情回答，不承诺价格、交期与退款责任。

## 不确定性处理（捞人）
无法确定时回复“稍等，我帮您确认一下”。
"""


def write_rules(path: Path) -> Path:
    path.write_text(SAMPLE_RULES, encoding="utf-8")
    return path


@pytest.fixture(autouse=True)
def _default_local_api_auth_off(monkeypatch: pytest.MonkeyPatch) -> None:
    """既有业务测试默认不启用本地 API 鉴权；鉴权专项测试显式传 True 覆盖。"""
    monkeypatch.setenv("LOCAL_API_AUTH_ENABLED", "false")


@pytest.fixture()
def settings_factory(tmp_path: Path) -> Callable[..., Settings]:
    def make(**overrides: object) -> Settings:
        base: dict[str, object] = {
            # 显式禁用 service/.env：本机可能已填真实凭据，测试不能依赖它
            "_env_file": None,
            # 既有业务测试保持免鉴权；专门的 API 鉴权测试会显式打开并验证真实门禁。
            "local_api_auth_enabled": False,
            "local_api_token": TEST_API_TOKEN,
            "llm_api_key": "test-key",
            "llm_base_url": "http://llm.invalid/v1",
            "llm_model": "test-model",
            "reply_rules_path": write_rules(tmp_path / "reply-rules.md"),
            "audit_log_path": tmp_path / "audit.jsonl",
            "trace_log_path": tmp_path / "traces.jsonl",
            "session_backend": "memory",
            "max_reply_chars": 200,
            # 测试默认不等待“打字时间”，避免整套用例变慢；需要验证延迟的用例显式打开
            "humanlike_typing_enabled": False,
            # 学习数据落 tmp，不写仓库 service/data；默认不启动每日总结定时任务
            "learning_data_dir": tmp_path / "learning",
            "learning_enabled": False,
        }
        base.update(overrides)
        return Settings(**base)  # type: ignore[arg-type]

    return make


@pytest.fixture()
def audit() -> InMemoryAuditLog:
    return InMemoryAuditLog()




@pytest.fixture()
def store() -> InMemorySessionStore:
    return InMemorySessionStore()


@pytest.fixture()
def machine(store: InMemorySessionStore, audit: InMemoryAuditLog) -> SessionMachine:
    return SessionMachine(store, audit, history_limit=10)


@pytest.fixture()
def channel() -> MockXianyuChannel:
    return MockXianyuChannel()


@pytest.fixture(autouse=True)
async def _connected_channel(channel: MockXianyuChannel) -> None:
    """假通道默认已连接：未连接发送会抛错，这是生产不变量，测试里统一先连上。"""
    await channel.connect()


@pytest.fixture()
def item() -> ItemInfo:
    return ItemInfo(
        item_id="item-1",
        title="手工皮具钱包 定制刻字",
        description="头层牛皮，可定制刻字，成色全新",
        price="168.00",
        condition="全新",
        attributes={"材质": "头层牛皮"},
    )
