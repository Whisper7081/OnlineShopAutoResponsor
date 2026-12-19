"""独立打包版后端入口（供 PyInstaller 打包为 backend.exe 后由 Electron 主进程拉起）。"""

from __future__ import annotations

import argparse
import multiprocessing
import sys

import uvicorn


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="xianyu-custom-agent standalone backend")
    parser.add_argument("--host", default="127.0.0.1", help="监听地址（默认 127.0.0.1）")
    parser.add_argument("--port", type=int, default=10086, help="监听端口（默认 10086）")
    return parser


def run(argv: list[str] | None = None) -> int:
    # PyInstaller 冻结后，看板抓取的独立子进程（spawn）需要 freeze_support 才能正常启动
    multiprocessing.freeze_support()
    args = build_parser().parse_args(argv)
    # 延迟导入 main，避免模块导入期触发 Settings / 规则加载，便于测试与打包分析
    from main import create_app

    app = create_app()
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")
    return 0


if __name__ == "__main__":
    sys.exit(run())
