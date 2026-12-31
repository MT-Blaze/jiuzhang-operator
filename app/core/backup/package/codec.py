from __future__ import annotations
import gzip
from pathlib import Path
from typing import IO, Any
from app.core.backup.package.files import BackupError
ZSTD_MAGIC = b"\x28\xb5\x2f\xfd"
GZIP_MAGIC = b"\x1f\x8b"
DEFAULT_LEVEL = 10
def _load_stdlib_zstd() -> Any | None:
    try:
        from compression import zstd
    except ImportError:
        return None
    return zstd
def _load_pip_zstd() -> Any | None:
    try:
        import zstandard
    except ImportError:
        return None
    return zstandard
ZSTD_MODULE = _load_stdlib_zstd() or _load_pip_zstd()
BACKEND = "zstd" if ZSTD_MODULE is not None else "gzip"
class _GzipWriter(gzip.GzipFile):
    def __init__(self, package: str | Path, level: int) -> None:
        super().__init__(str(package), "wb", compresslevel=min(9, max(1, level)))
def open_package(package: str | Path, mode: str = "rb", *, level: int | None = None) -> IO[bytes]:
    if mode.startswith("w"):
        if ZSTD_MODULE is None:
            return _GzipWriter(package, DEFAULT_LEVEL if level is None else level)
        return ZSTD_MODULE.ZstdFile(str(package), "wb", level=level)
    head = _magic(package)
    if head.startswith(GZIP_MAGIC):
        return gzip.GzipFile(str(package), "rb")
    if head.startswith(ZSTD_MAGIC):
        if ZSTD_MODULE is None:
            raise BackupError(
                "这份备份是 zstd 压缩，本机 Python 没有 zstd 能力："
                "请 pip install zstandard，或升级到 Python 3.14")
        return ZSTD_MODULE.ZstdFile(str(package), "rb")
    raise BackupError(f"备份包压缩格式无法识别：{Path(package).name}")
def _magic(package: str | Path) -> bytes:
    try:
        with open(str(package), "rb") as raw:
            return raw.read(4)
    except OSError as exc:
        raise BackupError(f"备份包读不出来：{exc}") from exc
def content_type() -> str:
    return "application/zstd" if BACKEND == "zstd" else "application/gzip"
