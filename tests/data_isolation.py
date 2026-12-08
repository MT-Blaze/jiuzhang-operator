"""测试进程的数据目录默认隔离（2026-12-08 真实 `data/pending.db` 被测试污染事故的治本）。

任何一次 `python -m unittest tests.<模块>` 都会先导入 `tests` 包，包入口
`tests/__init__.py` 立刻调用本模块的 :func:`install`：只要调用方没有显式给出
`JZO_DATA_DIR`，就把测试进程的数据根指到一个临时目录，进程退出时删除。

为什么放在 tests 包入口：测试模块在 import 阶段就会导入 `app.core.*`，而
`settings.data_dir` 是在求值时才读环境变量。钩子必须先于任何测试模块执行，
才挡得住「直接调服务函数、忘了打桩」的写法；`tests/__init__.py` 是唯一能保证
这一点的位置。

只影响测试进程：生产入口 `app.main` 从不 import `tests`，所以正常运行时
本模块一行都不会执行。

逃生口（按需二选一）：

* 显式设置 `JZO_DATA_DIR`（CI、探针、确实要独立的临时库）——本模块尊重调用方，
  不接管；
* 设置 `JZO_ALLOW_REAL_DATA=1`（也接受 true/yes/on）——完全关闭默认隔离，
  只留给确需读写真实 `data/` 的极少数测试/脚本，默认绝不使用。
"""

from __future__ import annotations

import atexit
import os
import shutil
import tempfile
import time
from pathlib import Path

DATA_ENV = "JZO_DATA_DIR"
ALLOW_REAL_ENV = "JZO_ALLOW_REAL_DATA"
PREFIX = "jzo-test-data-"

_created: Path | None = None


def _truthy(value: str) -> bool:
    return value.strip().lower() in {"1", "true", "yes", "on"}


def allow_real() -> bool:
    """调用方是否显式要求不隔离（`JZO_ALLOW_REAL_DATA=1`）。"""
    return _truthy(os.environ.get(ALLOW_REAL_ENV, ""))


def current_root() -> Path | None:
    """本进程自动创建的隔离目录；没有接管（调用方已给路径/已关闭）时回 `None`。"""
    return _created


def _temp_base() -> Path:
    """临时目录的父目录。

    本机受限环境里用户 TEMP 可能不可写，`tempfile.gettempdir()` 会回落到当前
    工作目录（也就是仓库根）。那种情况下改落到 `.system_generated/test-data/`，
    该目录已在 .gitignore 里，测试崩掉留下残渣也不会污染工作树。
    """
    project = Path(__file__).resolve().parents[1]
    base = Path(tempfile.gettempdir())
    try:
        inside_project = base.resolve().is_relative_to(project.resolve())
    except (OSError, ValueError):
        inside_project = False
    if inside_project or not base.is_dir():
        base = project / ".system_generated" / "test-data"
    base.mkdir(parents=True, exist_ok=True)
    return base


def install() -> Path | None:
    """幂等安装默认隔离；返回本次创建的临时目录（未接管时回 `None`）。"""
    global _created
    if _created is not None:
        return _created
    if allow_real():
        return None
    if os.environ.get(DATA_ENV, "").strip():
        return None
    root = Path(tempfile.mkdtemp(prefix=PREFIX, dir=str(_temp_base())))
    os.environ[DATA_ENV] = str(root)
    _created = root
    atexit.register(_cleanup)
    return root


def _cleanup() -> None:
    """进程退出时删除隔离目录；SQLite 句柄可能晚半拍释放，给三次重试。"""
    global _created
    root, _created = _created, None
    if root is None:
        return
    for _ in range(3):
        if not root.exists():
            return
        shutil.rmtree(root, ignore_errors=True)
        if root.exists():
            time.sleep(0.05)


__all__ = ["ALLOW_REAL_ENV", "DATA_ENV", "PREFIX", "allow_real", "current_root", "install"]
