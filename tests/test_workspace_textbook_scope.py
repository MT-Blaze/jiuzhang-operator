"""工作区教材版本偏好 → 大纲树生效版本 的解析契约。

为什么单独钉这一层：``POST /api/workspaces/textbook`` 只登记偏好，真正决定「树看哪一版」
的是活跃工作区 + 题库默认版本的回退链。偏好缺失、指向已不存在的版本、老库没有
``textbooks`` 表，都必须有确定行为，不能让树静默显示另一个版本。

运行：``.venv/Scripts/python.exe -m unittest tests.test_workspace_textbook_scope``
"""

from __future__ import annotations

import sys as _sys
from pathlib import Path as _path

_sys.path.insert(0, str(_path(__file__).resolve().parents[1]))


import os
import tempfile
import unittest
from pathlib import Path

from app.api import workspaces
from app.core.plugins.backend import client as backend_client
from app.core import toml_io
from app.core.config import settings
from tests import bank_v2_support

ROOT = Path(__file__).resolve().parents[1]
PLUGIN_SOURCE_DIR = bank_v2_support.plugin_source_dir()
PLUGIN_ID = bank_v2_support.PLUGIN_ID


class ActiveTextbookTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self._saved = (settings.workspace_id, os.environ.get("JZO_DATA_DIR"),
                       os.environ.get("JZO_PLUGINS_DIR"))
        os.environ["JZO_DATA_DIR"] = self.tmp.name
        os.environ["JZO_PLUGINS_DIR"] = str(PLUGIN_SOURCE_DIR)
        settings.workspace_id = "ws_probe"
        self.addCleanup(self._restore)

        bank_v2_support.install()
        self.addCleanup(bank_v2_support.uninstall)
        items = backend_client.call("bank.provider", "textbooks")
        self.default_id = next(item["id"] for item in items if item["is_default"])
        self.other_id = next(item["id"] for item in items
                             if item["id"] != self.default_id)
        self.registry = Path(self.tmp.name) / "workspaces.toml"
        self._write_registry("")

    def _restore(self) -> None:
        workspace_id, data_dir, plugins = self._saved
        settings.workspace_id = workspace_id
        for key, value in (("JZO_DATA_DIR", data_dir), ("JZO_PLUGINS_DIR", plugins)):
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    def _write_registry(self, textbook_id: str) -> None:
        toml_io.write(self.registry, {"workspaces": [
            {"id": "default", "name": "默认工作区", "created_at": "system"},
            {"id": "ws_probe", "name": "探针工作区", "created_at": "auto",
             "textbook_id": textbook_id},
        ]})

    def test_01_workspace_choice_wins(self) -> None:
        self._write_registry(self.other_id)
        self.assertEqual(workspaces.active_textbook_id(PLUGIN_ID), self.other_id)

    def test_02_missing_choice_falls_back_to_library_default(self) -> None:
        self._write_registry("")
        self.assertEqual(workspaces.active_textbook_id(PLUGIN_ID), self.default_id)

    def test_03_stale_choice_falls_back_to_library_default(self) -> None:
        self._write_registry("tb_ffffffff")
        self.assertEqual(workspaces.active_textbook_id(PLUGIN_ID), self.default_id,
                         "登记了库里不存在的版本时必须回落默认，不能把树清空")


if __name__ == "__main__":
    unittest.main()
