# -*- coding: utf-8 -*-
"""题库兼容面遗留结构测试。

2026-12-15 精简：旧 ``/api/bank/plugins/{id}/questions`` 新增 / 删除 / 随机 / 待审 /
大纲 / 考点笔记 / 一题多卷来源与 ``POST /api/basket`` 已随无前端入口功能整体退役，
原先围绕这些 HTTP 路由的 ``BankApiContractTest`` 一并删除；其余兼容能力由
``test_bank_engine_compat`` / ``test_bank_batch_io`` / ``test_bank_search`` 覆盖。

运行：``.venv/Scripts/python.exe -m unittest tests.test_bank_api``
"""

from __future__ import annotations

import sys as _sys
from pathlib import Path as _path

_sys.path.insert(0, str(_path(__file__).resolve().parents[1]))

import importlib
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path

from app.core.config import plugin_source_root, settings  # noqa: E402
from app.core.plugins.contract import manifests  # noqa: E402
from tests import bank_v2_support  # noqa: E402
from tests.core_sources import plugin_bundle, stage_source  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
PLUGIN_SOURCE_DIR = plugin_source_root() or (ROOT / "plugins")
PLUGIN_ID = "org.jiuzhang.bank-engine"


class LegacyWideTableSeedTest(unittest.TestCase):
    """v0.6.2 的 bank_questions 宽表放在 v2 文件名下：builder 备份后重建空库。"""

    def test_wide_table_database_is_backed_up_and_rebuilt(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        tmp_root = Path(tmp.name)
        data_dir = tmp_root / "data"
        plugins_dir = tmp_root / "plugins"
        data_dir.mkdir(parents=True)
        previous_data = os.environ.get("JZO_DATA_DIR")
        previous_plugins = os.environ.get("JZO_PLUGINS_DIR")
        previous_workspace = settings.workspace_id
        os.environ["JZO_DATA_DIR"] = str(data_dir)
        os.environ["JZO_PLUGINS_DIR"] = str(plugins_dir)
        settings.workspace_id = None

        def restore() -> None:
            bank_v2_support.uninstall()
            for value, var in (
                (previous_data, "JZO_DATA_DIR"),
                (previous_plugins, "JZO_PLUGINS_DIR"),
            ):
                if value is None:
                    os.environ.pop(var, None)
                else:
                    os.environ[var] = value
            settings.workspace_id = previous_workspace

        self.addCleanup(restore)
        bank_v2_support.prepare_plugins_dir(plugins_dir)
        bank_v2_support.install()
        engine_path = bank_v2_support.engine_db_path()
        bank_v2_support.uninstall()
        engine_path.unlink(missing_ok=True)

        con = sqlite3.connect(engine_path)
        try:
            con.execute("CREATE TABLE bank_questions (id TEXT PRIMARY KEY, stem TEXT NOT NULL)")
            con.execute("INSERT INTO bank_questions (id, stem) VALUES ('q_legacy_000001', '旧宽表题')")
            con.commit()
        finally:
            con.close()

        bank_v2_support.install()
        backups = list(engine_path.parent.glob(engine_path.name + ".invalid-*.bak"))
        self.assertEqual(len(backups), 1, "结构损坏必须先备份")
        items, total = bank_v2_support.list_questions(PLUGIN_ID)
        self.assertEqual(total, 0)
        self.assertEqual(items, [])
        backend = bank_v2_support._load_backend(PLUGIN_ID)
        paths_mod = importlib.import_module(backend.__name__ + ".bank_engine.paths")
        con = sqlite3.connect(engine_path)
        try:
            self.assertEqual(
                int(con.execute("PRAGMA user_version").fetchone()[0]),
                paths_mod.SCHEMA_VERSION,
            )
            self.assertNotIn(
                "bank_questions",
                {row[0] for row in con.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                )},
            )
        finally:
            con.close()


class StageRelayContractTest(unittest.TestCase):
    """插件数据通道必须白名单化，且插件自报的 plugin_id 不被采信。"""

    def test_stage_relay_whitelist_and_plugin_scoping(self) -> None:
        source = stage_source()
        for method in ("bank.list", "bank.stats", "bank.get", "bank.update",
                       "bank.engine_create", "bank.engine_meta", "bank.engine_knowledge",
                       "basket.list", "basket.remove", "basket.clear"):
            self.assertIn(f'"{method}"', source)
        for gone in ("bank.random", "bank.create", "bank.delete", "bank.review",
                     "bank.topic_notes", "bank.sources", "bank.topics"):
            self.assertNotIn(f'"{gone}"', source, "已退役的 Host API 方法不应再留在宿主白名单")
        self.assertNotIn('payload.plugin_id', source)
        self.assertIn("/api/bank/plugins/\" + encodeURIComponent(pluginId)", source)
        self.assertIn('"X-JZO-Token": token', source)
        self.assertIn("RELAY_MAX_PER_WINDOW", source)
        # 一题多卷的 sources 只放行关系字段，宿主要把契约外的键挡在库外
        self.assertIn("function sourceList(", source)
        self.assertIn('clean[field] = value.trim().slice(0, SOURCE_FIELD_LIMITS[field])', source)

    def test_bank_create_is_scoped_and_permission_checked(self) -> None:
        source = stage_source()
        # 写入目标不再写死官方库：宿主只认底座解析出的活跃 provider
        self.assertNotIn("BANK_PROVIDER_DEFAULT", source,
                         "插件 id 不许再写进宿主运行时")
        self.assertIn("bankProviderBase()", source)
        self.assertNotIn("CANONICAL_BANK_ID", source, "宿主里不该再有写死的公共题库常量")
        self.assertIn('.indexOf("questions:write")', source)
        self.assertIn('emit("system.question_updated"', source)

    def test_three_end_editing_protocol(self) -> None:
        """三端分离：存储端/输出端只读，改题一律经 system.open_editor 跳录题端。"""
        source = stage_source()
        self.assertIn('"system.open_editor"', source)
        self.assertIn('"system.return_from_editor"', source)
        self.assertNotIn("EDITOR_PLUGIN_ID", source,
                         "录题端身份只认 question.edit 能力")
        self.assertIn("function isEditorPluginId(", source)
        # 公共真题库的只读通道也归到 canonical，录题端才不会查自己的空库
        self.assertIn("var sharedBase = ", source)
        for channel in ('sharedBase + "/questions/',):
            self.assertIn(channel, source)
        bank_manifest = manifests.load_manifest(PLUGIN_SOURCE_DIR / "org.jiuzhang.bank-engine")
        self.assertEqual(bank_manifest["permissions"], ["questions:read", "questions:write"])
        self.assertFalse(bank_manifest.get("headless", False))
        self.assertTrue(bank_manifest["slots"])
        self.assertIn("entry", bank_manifest)
        for plugin in ("org.jiuzhang.paper-gen",):
            js = plugin_bundle(plugin)
            self.assertIn("system.question_updated", js, plugin)


if __name__ == "__main__":
    unittest.main()
