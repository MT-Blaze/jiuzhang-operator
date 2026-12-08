# -*- coding: utf-8 -*-
"""测试进程数据目录隔离的回归（2026-12-08 真实 pending.db 被测试污染事故）。

两条判据：

1. 未显式设置 `JZO_DATA_DIR` 时，测试进程里 `settings.data_dir` 必须指向
   `tests.data_isolation` 自动建的临时目录；
2. 把那个临时目录故意删掉后，写库入口仍能自己把目录建回来（`pending.db.connect`
   的 `mkdir(parents=True)`），证明测试不依赖任何预先存在的真实数据目录。
"""

from __future__ import annotations

try:  # 录题后端已迁入插件：把模块名挂回历史路径供断言复用
    from tests import editor_v2_support  # noqa: F401
except ModuleNotFoundError:  # 直接按脚本路径运行时补一次仓库根
    import sys as _sys, pathlib as _path
    _sys.path.insert(0, str(_path.Path(__file__).resolve().parents[1]))
    from tests import editor_v2_support  # noqa: F401

import shutil
import sqlite3
import unittest
from pathlib import Path

from app.core.config import settings
from tests import data_isolation


class DefaultIsolationTest(unittest.TestCase):
    def test_01_settings_data_dir_points_into_temp_root(self) -> None:
        root = data_isolation.current_root()
        self.assertIsNotNone(
            root,
            "测试进程没有接管 JZO_DATA_DIR：检查 tests/__init__.py 是否还在调用 "
            "tests.data_isolation.install()，以及调用方是否设置了 JZO_ALLOW_REAL_DATA。",
        )
        assert root is not None
        live = Path(settings.data_dir).resolve()
        print("[data-isolation] JZO_DATA_DIR=%s" % root)
        print("[data-isolation] settings.data_dir=%s" % live)
        self.assertEqual(live, root.resolve())

    def test_02_deleted_temp_dir_is_recreated_by_write_entry(self) -> None:
        root = data_isolation.current_root()
        self.assertIsNotNone(root)
        assert root is not None
        shutil.rmtree(root, ignore_errors=True)
        self.assertFalse(root.exists(), "故意删掉的隔离目录应当真的没了")

        from app.core.pending import service

        created = service.create_batch(source_name="隔离自建回归.pdf")
        self.assertTrue(root.is_dir(), "写库入口没有把数据目录建回来")
        db = root / "pending.db"
        self.assertTrue(db.is_file(), "pending.db 没有落在隔离目录里")
        self.assertRegex(str(created.get("batch_id") or ""), r"^B-\d+$")
        con = sqlite3.connect(str(db))
        try:
            row = con.execute(
                "SELECT batch_id FROM batches WHERE batch_id = ?",
                (created["batch_id"],),
            ).fetchone()
        finally:
            con.close()
        self.assertIsNotNone(row, "新建批次没有写进隔离库")


if __name__ == "__main__":
    unittest.main()
