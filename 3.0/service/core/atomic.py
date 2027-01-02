"""同目录临时文件 + fsync + replace；失败不损坏已提交版本。

Windows 上杀毒/索引服务会短暂占用目标文件，使 `os.replace` 偶发 `PermissionError`
（WinError 5）。这里只做有界重试，不改变原子替换语义：要么替换成功，要么抛错并保留旧版本。
"""

import contextlib
import os
import tempfile
import time
from pathlib import Path

_REPLACE_ATTEMPTS = 5
_REPLACE_DELAY_SECONDS = 0.02


def replace_with_retry(source: str | Path, target: str | Path) -> None:
    for attempt in range(_REPLACE_ATTEMPTS):
        try:
            os.replace(source, target)
            return
        except PermissionError:
            if attempt == _REPLACE_ATTEMPTS - 1:
                raise
            time.sleep(_REPLACE_DELAY_SECONDS)


def atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, name = tempfile.mkstemp(dir=path.parent, prefix=".write-", suffix=".tmp")
    try:
        with os.fdopen(handle, "wb") as file:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        replace_with_retry(name, path)
    finally:
        with contextlib.suppress(OSError):
            os.unlink(name)
