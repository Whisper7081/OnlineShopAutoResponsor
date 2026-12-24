"""将可导入的 AstrBot 插件与上游许可打包，排除配置、缓存、测试和 SDK 环境。"""

from __future__ import annotations

import argparse
from hashlib import sha256
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = "astrbot_plugin_xianyu_shop"
FILES = (
    "__init__.py",
    "main.py",
    "metadata.yaml",
    "adapter.py",
    "service.py",
    "transport.py",
    "_xianyu_worker.py",
    "policy.py",
    "reply-rules.md",
    "README.md",
    "README.en.md",
)


def package(destination: Path) -> str:
    destination.mkdir(parents=True, exist_ok=True)
    archive = destination / f"{PLUGIN}.zip"
    sources = [ROOT / PLUGIN / name for name in FILES] + [ROOT.parent / "LICENSE"]
    content = {f"{PLUGIN}/{path.name}": path.read_bytes() for path in sources}
    with ZipFile(archive, "w") as target:
        for entry, data in sorted(content.items()):
            info = ZipInfo(entry, (2026, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            target.writestr(info, data, compress_type=ZIP_DEFLATED, compresslevel=9)
    with ZipFile(archive) as check:
        if set(check.namelist()) != set(content) or any(
            check.read(k) != value for k, value in content.items()
        ):
            raise ValueError("插件压缩包复核失败")
    digest = sha256(archive.read_bytes()).hexdigest()
    result = f"{digest}  {archive.name}\n"
    archive.with_suffix(".zip.sha256").write_text(result, encoding="utf-8")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "dist")
    print(package(parser.parse_args().output), end="")
