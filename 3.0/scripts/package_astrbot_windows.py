"""Build a portable x64 AstrBot backend from two isolated uv-managed CPython installs."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from package_astrbot import PLUGIN, ROOT, package

SOURCES = ROOT / "scripts" / "astrbot_windows"
UV_FILES = {
    "uv.exe": "f94eddb81f3addca6ef8f2361a70c3edde31adcbd1000a55fc6674306ae0b1e7",
    "LICENSE-MIT": "860e3d7a86b84e6a7012c7a635fc64df475cebc6cce34dfeb73a5982ec58176c",
    "LICENSE-APACHE": "c71d239df91726fc519c6eb72d318ec65820627232b2f796219e87dcf35d0ab4",
}
ARCHIVE = "backend-3.0-astrbot-win-x64.zip"
MEDIA = {".mp3", ".wav", ".aac", ".m4a", ".ogg", ".flac", ".mp4", ".mid", ".midi"}


def run(*args: str | Path) -> str:
    return subprocess.check_output(args, encoding="utf-8").strip()


def install(target: Path, version: str, requirement: str) -> None:
    source = Path(
        run(
            "uv",
            "python",
            "find",
            "--system",
            "--no-project",
            "--managed-python",
            "--resolve-links",
            version,
        )
    ).parent
    if not source.name.startswith(f"cpython-{version}.") or "windows-x86_64" not in source.name:
        raise ValueError(f"Expected uv-managed x64 CPython {version}")
    # Start without the builder's installed packages, scripts or bytecode.
    shutil.copytree(
        source,
        target,
        ignore=shutil.ignore_patterns(
            "site-packages",
            "Scripts",
            "__pycache__",
            "*.pyc",
            "EXTERNALLY-MANAGED",
            "include",
            "libs",
            "BUILD",
            ".git",
            "*.pdb",
        ),
    )
    python = target / "python.exe"
    run(
        python,
        "-I",
        "-B",
        "-c",
        "import sys,pathlib; assert pathlib.Path(sys.prefix).samefile(sys.argv[1])",
        target,
    )
    run("uv", "pip", "install", "--python", python, "--link-mode", "copy", requirement)
    # Generated console wrappers have absolute build paths. The launcher uses Python directly.
    if (target / "Scripts").is_dir():
        shutil.rmtree(target / "Scripts")
    for folder, _, names in os.walk(target):
        for name in names:
            if Path(name).suffix.lower() in MEDIA | {".pyc"}:
                (Path(folder) / name).unlink()


def stage(base: Path, uv_dir: Path | None) -> None:
    base.mkdir()
    if uv_dir:
        tools = base / "tools"
        tools.mkdir()
        for name, digest in UV_FILES.items():
            data = (uv_dir / name).read_bytes()
            if hashlib.sha256(data).hexdigest() != digest:
                raise ValueError(f"Expected official uv 0.12.19 for Windows x64: {name}")
            (tools / name).write_bytes(data)
        for name in ("host.txt", "sdk.txt"):
            shutil.copyfile(SOURCES / name, tools / name)
    else:
        install(base / "runtime", "3.12", "astrbot==4.30.5")
        install(base / "sdk", "3.11", "pyxianyu==1.0.0")
    compiler = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    subprocess.run(
        [
            compiler,
            "/nologo",
            "/codepage:65001",
            "/platform:x64",
            "/optimize+",
            "/target:exe",
            f"/out:{base / 'backend.exe'}",
            SOURCES / "Launcher.cs",
            SOURCES / "Installer.cs",
        ],
        check=True,
    )
    package(base)
    for source in (
        SOURCES / "bootstrap.py",
        SOURCES / "NOTICE.md",
        ROOT.parent / "LICENSE",
        ROOT / PLUGIN / "README.md",
        ROOT / PLUGIN / "README.en.md",
    ):
        shutil.copyfile(source, base / source.name)


def verify(base: Path) -> dict[str, str]:
    expected = {
        "backend.exe",
        "bootstrap.py",
        "NOTICE.md",
        "LICENSE",
        "README.md",
        "README.en.md",
        f"{PLUGIN}.zip",
        f"{PLUGIN}.zip.sha256",
    }
    if (base / "tools").is_dir():
        expected.add("tools")
    else:
        expected.update({"runtime", "sdk"})
    if {p.name for p in base.iterdir()} != expected:
        raise ValueError("Expected a pristine staging directory. Do not package a used instance.")
    paths = [str(p) for p in (base, ROOT, Path.home())]
    markers = [
        s.encode(codec)
        for p in paths
        for s in (p, p.replace("\\", "/"))
        for codec in ("utf-8", "utf-16-le")
    ]
    hashes = {}
    for directory, dirs, files in os.walk(base):
        for name in dirs + files:
            path = Path(directory) / name
            if path.is_symlink() or getattr(path, "is_junction", lambda: False)():
                raise ValueError(f"Unexpected link: {path}")
        for name in files:
            path = Path(directory) / name
            if (
                name.lower().startswith(".env")
                or name in {"direct_url.json", "pyvenv.cfg"}
                or path.suffix.lower()
                in MEDIA | {".db", ".log", ".sqlite", ".sqlite3", ".key", ".pfx", ".p12", ".pyc"}
            ):
                raise ValueError(f"Unexpected artifact: {path}")
            data = path.read_bytes()
            if any(marker in data for marker in markers):
                raise ValueError(f"Embedded builder path: {path}")
            hashes[path.relative_to(base).as_posix()] = hashlib.sha256(data).hexdigest()
    return hashes


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "dist")
    parser.add_argument(
        "--uv-dir", type=Path, help="Build the online installer with uv.exe and both uv licenses"
    )
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--stage-only", action="store_true")
    group.add_argument("--zip-only", action="store_true")
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    base = output / "backend"
    manifest = output / "backend.files.json"
    if not args.zip_only:
        stage(base, args.uv_dir)
    files = verify(base)
    if args.zip_only:
        if files != json.loads(manifest.read_text("utf-8")):
            raise ValueError("Staging directory changed since build. Rebuild in a new directory.")
    else:
        manifest.write_text(json.dumps(files, sort_keys=True), encoding="utf-8")
    if args.stage_only:
        print(base)
        return
    archive = output / (
        ARCHIVE if (base / "tools").is_dir() else ARCHIVE.replace(".zip", "-offline.zip")
    )
    with ZipFile(archive, "w", compression=ZIP_DEFLATED, compresslevel=5) as zipfile:
        for name in sorted(files):
            zipfile.write(base / name, "backend/" + name)
    with archive.open("rb") as f:
        digest = hashlib.file_digest(f, "sha256").hexdigest()
    result = f"{digest}  {archive.name}\n"
    archive.with_suffix(".zip.sha256").write_text(result, encoding="utf-8")
    print(result, end="")


if __name__ == "__main__":
    main()
