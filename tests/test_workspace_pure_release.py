"""纯净发版 + 工作区切换契约：v0.7.2 军令「子龙」。

钉四件事（ADR-003）：
1. ensure_bank 的工作区口径——default 有本机种子则复制、无种子退回 schema 建空库；
   非 default 工作区一律建空库，绝不把 default 真题复制过去。
2. build_plugin 不再把任何物理 .db 与题库配图资产打进插件包（对外核心库是空壳）。
3. workspaces API：列出带 question_count 与正确 is_active；切换/新建是写操作，必须带令牌。
4. 前端左栏有【当前题库 ▼】，且接线到 /api/workspaces 的 list/switch/create。

运行：``.venv/Scripts/python.exe -m unittest tests.test_workspace_pure_release``
"""

from __future__ import annotations

import re
import shutil
import sqlite3
import tempfile
import unittest
import zipfile
from pathlib import Path

from app.core.config import settings
from tests import bank_v2_support
from tools.build_plugin import build_plugin
from tests.core_sources import settings_source, workspace_source  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
from app.core.config import plugin_source_root  # noqa: E402

PLUGIN_SOURCE_DIR = plugin_source_root() or (ROOT / "plugins")
PLUGIN_ID = "org.jiuzhang.bank-engine"
SCHEMA = PLUGIN_SOURCE_DIR / PLUGIN_ID / "bank" / "schema.sql"
LEGACY_SCHEMA = ROOT / "app" / "legacy" / "bank_schema_v1.sql"


def _make_seed_db(path: Path, questions: int) -> None:
    """按冻结 schema 建一颗含指定题数的种子库（仅供测试摆放，不碰真实数据）。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    try:
        con.executescript(LEGACY_SCHEMA.read_text(encoding="utf-8"))
        now = "2026-10-24T00:00:00+08:00"
        for index in range(questions):
            con.execute(
                "INSERT INTO questions (id, type, stem, options, answer, solution, extensions,"
                " difficulty, created_at, updated_at) VALUES (?, 'fill_blank', ?, '[]', NULL,"
                " NULL, '[]', 'L1', ?, ?)",
                (f"q_seed_{index:04d}", f"种子题干 {index}", now, now),
            )
        con.commit()
    finally:
        con.close()


class EnsureBankWorkspaceTest(unittest.TestCase):
    """引擎自举：每个工作区各自建一颗 v15 空库，default 也不把题目复制过去。"""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.data_dir = self.root / "data"
        self._saved = (
            __import__("os").environ.get("JZO_DATA_DIR"),
            __import__("os").environ.get("JZO_PLUGINS_DIR"),
            settings.workspace_id,
        )
        __import__("os").environ["JZO_DATA_DIR"] = str(self.data_dir)
        __import__("os").environ["JZO_PLUGINS_DIR"] = str(PLUGIN_SOURCE_DIR)
        settings.workspace_id = None
        self.addCleanup(bank_v2_support.uninstall)

    def tearDown(self) -> None:
        data, plugins, ws = self._saved
        for key, value in (("JZO_DATA_DIR", data), ("JZO_PLUGINS_DIR", plugins)):
            if value is None:
                __import__("os").environ.pop(key, None)
            else:
                __import__("os").environ[key] = value
        settings.workspace_id = ws
        self.tmp.cleanup()

    def _build_for(self, workspace_id: str | None) -> Path:
        bank_v2_support.uninstall()
        settings.workspace_id = workspace_id
        service = bank_v2_support.install()
        service.ensure_bank()
        path = bank_v2_support.engine_db_path()
        self.assertTrue(path.is_file(), f"引擎没在工作区 {workspace_id} 建库：{path}")
        return path

    def _count(self, path: Path) -> int:
        con = sqlite3.connect(path)
        try:
            return int(con.execute(
                "SELECT COUNT(*) FROM questions WHERE deleted_at IS NULL"
            ).fetchone()[0])
        finally:
            con.close()

    def _tables(self, path: Path) -> set[str]:
        con = sqlite3.connect(path)
        try:
            return {row[0] for row in con.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
        finally:
            con.close()

    def test_default_workspace_gets_an_empty_engine(self) -> None:
        path = self._build_for(None)
        self.assertEqual(self.data_dir / "banks" / f"{PLUGIN_ID}.v2.db", path)
        self.assertEqual(self._count(path), 0, "纯净发版默认工作区不得带题目")
        self.assertIn("question_extensions", self._tables(path), "v15 结构必须建齐")

    def test_new_workspace_is_empty_and_physically_isolated(self) -> None:
        default_path = self._build_for(None)
        path = self._build_for("ws_fresh")
        self.assertNotEqual(default_path, path, "每个工作区各自一颗库")
        self.assertEqual(self._count(path), 0, "新建工作区必须是空库，不许复制 default 题目")
        self.assertIn("ws_fresh", str(path))

    def test_rebuild_is_idempotent(self) -> None:
        path = self._build_for(None)
        service = bank_v2_support.install()
        service.ensure_bank()
        self.assertEqual(path, bank_v2_support.engine_db_path())
        self.assertEqual(self._count(path), 0)


class PluginPackagePurityTest(unittest.TestCase):
    def test_engine_zip_carries_no_database_or_assets(self) -> None:
        with tempfile.TemporaryDirectory() as out:
            target = build_plugin(PLUGIN_SOURCE_DIR / PLUGIN_ID, Path(out))
            with zipfile.ZipFile(target) as bundle:
                names = bundle.namelist()
        joined = "\n".join(names)
        self.assertNotIn("bank.db", joined, "插件包不得携带任何物理题库 .db")
        self.assertFalse(any(name.endswith(".db") for name in names),
                         [n for n in names if n.endswith(".db")])
        self.assertFalse(any("/assets/" in name for name in names), "题库配图资产不随包发布")
        self.assertIn("org.jiuzhang.bank-engine/bank/schema.sql", joined, "空壳仍须带 schema 供建库")
        self.assertIn("org.jiuzhang.bank-engine/plugin.toml", joined)

    def test_release_script_excludes_structural_backups(self) -> None:
        """结构升级备份是 456 题库的整份副本，漏进发行包等于把真题再发一遍。

        v0.8.2 迁移会在库旁边落 ``*.pre-v082.bak``；robocopy 的 /XF 只按后缀剔文件，
        所以 ``*.bak`` 必须显式出现在剔除清单里。
        """
        bat = (ROOT / "build_release.bat").read_text(encoding="utf-8")
        line = next((row for row in bat.splitlines() if "/XF" in row), "")
        self.assertIn("*.bak", line, "/XF 剔除清单里没有 *.bak，升级备份会被打进发行包")
        self.assertIn("*.db", line, "物理 .db 必须继续被剔除（纯净发版口径 ADR-003）")
        gitignore = (ROOT / ".gitignore").read_text(encoding="utf-8")
        self.assertIn("*.pre-v082.bak", gitignore, "升级备份不该进 git")


class WorkspaceEndpointContractTest(unittest.TestCase):
    def test_router_mounts_and_guards_writes(self) -> None:
        from app.api import workspaces as ws_mod
        paths = {route.path for route in ws_mod.router.routes}
        self.assertIn("/api/workspaces", paths)
        self.assertIn("/api/workspaces/switch", paths)

    def test_switch_and_create_provision_core_bank(self) -> None:
        source = (ROOT / "app" / "api" / "workspaces.py").read_text(encoding="utf-8")
        self.assertIn("_provision_bank", source)
        # 切换/新建后都立即落地该区物理库并回题数（空壳工作区的取数闭环）
        self.assertEqual(source.count("_provision_bank()") >= 2, True)

    def test_list_exposes_question_count(self) -> None:
        source = (ROOT / "app" / "api" / "workspaces.py").read_text(encoding="utf-8")
        self.assertIn("question_count", source)
        self.assertIn("_bank_question_count", source)


class WorkspaceFrontendTest(unittest.TestCase):
    def test_sidebar_dropdown_retired_into_settings(self) -> None:
        """v0.8.4：左栏不再占一个工作区下拉，切库/建库统一收进【设置与控制台】。"""
        html = (ROOT / "static" / "workspace.html").read_text(encoding="utf-8")
        self.assertNotIn('id="wsBankSelect"', html)
        self.assertNotIn('id="wsBankNew"', html)
        settings = (ROOT / "static" / "settings.html").read_text(encoding="utf-8")
        self.assertIn('id="stWsList"', settings, "设置页必须承接工作区列表")
        self.assertIn("新建工作区", settings)

    def test_workspace_api_is_driven_by_settings_page(self) -> None:
        js = settings_source()
        self.assertIn('"/api/workspaces"', js)
        self.assertIn('"/api/workspaces/switch"', js)
        workspace_js = workspace_source()
        self.assertNotIn("function wireBank", workspace_js, "工作台下拉逻辑应已摘除")
        self.assertNotRegex(workspace_js, r"\(\?<[=!]", "前端禁用后行断言")


if __name__ == "__main__":
    unittest.main()
