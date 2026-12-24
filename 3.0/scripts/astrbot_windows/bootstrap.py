"""Start the portable Windows edition. All persistent settings live beside the launcher."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from hashlib import sha256
from importlib.metadata import distribution
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parent
PLUGIN = "astrbot_plugin_xianyu_shop"
ARCHIVE = ROOT / f"{PLUGIN}.zip"
SDK = ROOT / "sdk" / "python.exe"
if not SDK.is_file():
    SDK = ROOT / "sdk" / "Scripts" / "python.exe"
HELP = """backend.exe [--check | --init-only | --help]
  (no arguments)  启动本机面板 / Start the local dashboard at http://127.0.0.1:6185/
  --check         检查运行环境和插件包 / Check bundled runtimes and plugin archive
  --init-only     初始化本地数据和插件 / Prepare data and plugin without starting a server
  --help          帮助 / Show this help
Keep the entire backend folder together. 请完整解压，勿单独移动 EXE。
"""


def check_archive() -> None:
    expected = ARCHIVE.with_suffix(".zip.sha256").read_text("utf-8").split()[0]
    if sha256(ARCHIVE.read_bytes()).hexdigest() != expected:
        raise ValueError("插件包校验失败 / Plugin checksum mismatch")
    with ZipFile(ARCHIVE) as archive:
        names = archive.namelist()
        required = {"metadata.yaml", "main.py", "_xianyu_worker.py", "reply-rules.md"}
        for name in names:
            folder, _, leaf = name.partition("/")
            if (
                folder != PLUGIN
                or not leaf
                or leaf in {".", ".."}
                or any(ch in leaf for ch in "/\\:")
            ):
                raise ValueError("异常插件目录 / Unexpected plugin archive path")
            required.discard(leaf)
        if required or len(set(names)) != len(names) or archive.testzip() is not None:
            raise ValueError("插件包不完整 / Incomplete plugin archive")


def verify_bundle() -> None:
    host = distribution("astrbot")
    dashboard = host.locate_file("astrbot/dashboard/dist/index.html")
    if host.version != "4.30.5" or not dashboard.is_file() or not SDK.is_file():
        raise RuntimeError("请完整解压 / Missing runtime, bundled dashboard or SDK")
    check_archive()
    with tempfile.TemporaryDirectory() as temp:
        worker = "_xianyu_worker.py"
        with ZipFile(ARCHIVE) as archive:
            (Path(temp) / worker).write_bytes(archive.read(f"{PLUGIN}/{worker}"))
        safe = {"SYSTEMROOT", "WINDIR", "TEMP", "TMP", "TMPDIR"}
        subprocess.run(
            [str(SDK), "-I", "-B", "-X", "utf8", worker, "--check"],
            check=True,
            cwd=temp,
            env={key: val for key, val in os.environ.items() if key.upper() in safe},
            timeout=45,
        )
    print(f"AstrBot {host.version} + WebUI + {PLUGIN} OK", flush=True)


def install_plugin() -> None:
    plugins = ROOT / "data" / "plugins"
    plugins.mkdir(parents=True, exist_ok=True)
    target = plugins / PLUGIN
    if target.exists():
        if not all((target / file).is_file() for file in ("metadata.yaml", "main.py")):
            raise RuntimeError("已有插件目录不完整，请备份后修复 / Repair existing plugin first")
        print("保留已安装的插件 / Keeping the installed plugin", flush=True)
        return
    with tempfile.TemporaryDirectory(dir=plugins, prefix=".install-") as temp:
        with ZipFile(ARCHIVE) as archive:
            archive.extractall(temp)
        (Path(temp) / PLUGIN).rename(target)
    print("已安装闲鱼插件 / Installed Xianyu plugin", flush=True)


def main(args: list[str]) -> int:
    if args == ["--help"]:
        print(HELP)
        return 0
    if args and args not in (["--check"], ["--init-only"]):
        print(HELP, file=sys.stderr)
        return 2
    os.chdir(ROOT)
    os.environ.update(
        ASTRBOT_ROOT=str(ROOT),
        DASHBOARD_HOST="127.0.0.1",
        DASHBOARD_PORT="6185",
        XIANYU_PYTHON=str(SDK),
    )
    verify_bundle()
    if args == ["--check"]:
        return 0

    from astrbot.cli.__main__ import cli

    if not (ROOT / ".astrbot").exists():
        cli.main(args=["init", "--yes"], prog_name="astrbot", standalone_mode=False)
    install_plugin()
    if not args:
        print("本机管理面板 / Local dashboard  http://127.0.0.1:6185/", flush=True)
        cli.main(args=["run"], prog_name="astrbot", standalone_mode=False)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main(sys.argv[1:]))
    except KeyboardInterrupt:
        raise SystemExit(130) from None
    except Exception as exc:
        print(f"启动失败 / Startup failed ({type(exc).__name__}): {exc}", file=sys.stderr)
        raise SystemExit(1) from None
