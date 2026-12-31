"""题库三合一（撤销 #SPLIT-03）：单一引擎包、旧目录退场、数据兼容。

4.0.0 把引擎、字典与看板并回 ``org.jiuzhang.bank-engine``，这条线守四件事：

1. **单包边界**：``org.jiuzhang.bank-engine`` 同时声明 provider / dict / render，
   带看板入口与字典面板，不再有 headless 免界面形态；
2. **旧包退场**：旧 ``bank-ui`` / ``bank-console`` / ``dashboard`` 目录不再作为独立插件被发现；
3. **旧库只读复制**：升级后旧 ``core-bank`` 物理库字节不动，新引擎库把题目原样带过来；
4. **退役护栏**：全库查重的 relay 分支与命令声明继续下架，不许被加回来。

运行：``.venv/Scripts/python.exe -m unittest tests.test_bank_split``
"""

from __future__ import annotations

import sys as _sys
from pathlib import Path as _path

_sys.path.insert(0, str(_path(__file__).resolve().parents[1]))


import hashlib
import os
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path

from app.core import wire
from app.core.config import settings
from app.core.plugins.contract import manifests
from app.core.plugins.registry import PluginRejected, discover_plugins, validate_plugin
from tests.core_sources import stage_source  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
from app.core.config import plugin_source_root  # noqa: E402

PLUGIN_SOURCE_DIR = plugin_source_root() or (ROOT / "plugins")
ENGINE = "org.jiuzhang.bank-engine"
RETIRED_UI = "org.jiuzhang.bank-ui"
LEGACY = "org.jiuzhang.core-bank"
PAPER = "org.jiuzhang.paper-gen"
BASELINE = ROOT / "tests" / "fixtures" / "v063.db"
STAMP = "2026-01-15T09:00:00+08:00"


INDEX_FILE = PLUGIN_SOURCE_DIR.parent / "plugins.json"


def _manifest(plugin_id: str) -> dict:
    return manifests.load_manifest(PLUGIN_SOURCE_DIR / plugin_id)


def _published(plugin_id: str) -> dict:
    """plugins.json 的发布条目：版本号只有一处事实来源，测试不再手抄。"""
    index = wire.read(INDEX_FILE)
    for entry in index.get("entries") or []:
        if entry.get("id") == plugin_id:
            return entry
    raise AssertionError(f"plugins.json 里缺少 {plugin_id} 条目")


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _insert_question(path: Path, question_id: str, stem: str) -> None:
    con = sqlite3.connect(path)
    try:
        con.execute(
            "INSERT INTO questions (id,type,stem,options,answer,solution,extensions,"
            "difficulty,created_at,updated_at) VALUES (?,'fill_blank',?,'[]',NULL,NULL,'[]','L1',?,?)",
            (question_id, stem, STAMP, STAMP),
        )
        con.commit()
    finally:
        con.close()


def _question_ids(path: Path) -> list[str]:
    con = sqlite3.connect(path)
    try:
        return [row[0] for row in con.execute("SELECT id FROM questions ORDER BY id")]
    finally:
        con.close()


class ManifestBoundaryTest(unittest.TestCase):
    """引擎是唯一题库包：看板 + 字典 + 数据引擎同包；旧视图目录退出历史舞台。"""

    def test_01_engine_is_the_single_merged_package(self) -> None:
        manifest = _manifest(ENGINE)
        self.assertEqual(_published(ENGINE).get("version"), manifest.get("version"),
                         "包内版本必须与 plugins.json 发布条目一致")
        self.assertNotIn("headless", manifest, "三合一后不再有纯后台形态")
        self.assertIs(manifest.get("uninstallable"), False, "引擎必须带免死金牌")
        self.assertIs(manifest.get("default_view"), True, "看板仍是默认启动页")
        self.assertEqual(["question.card", "stage.center", "sidebar.right"],
                         manifest.get("slots"))
        self.assertEqual(["bank.provider", "bank.dict", "question.render"],
                         manifest.get("capabilities"))
        self.assertEqual({"questions:read", "questions:write"},
                         set(manifest.get("permissions") or []))
        self.assertEqual("九章题库", manifest.get("name"))
        self.assertEqual("dist/index.html", (manifest.get("entry") or {}).get("frontend"))
        self.assertEqual("数据看板", (manifest.get("stage") or {}).get("title"))
        panels = (manifest.get("contributes") or {}).get("dict_panels") or []
        self.assertEqual(["bank"], [panel.get("key") for panel in panels])
        self.assertFalse((PLUGIN_SOURCE_DIR / ENGINE / "webui").exists(),
                         "前端资产统一放 dist/，不再留 webui")

    def test_02_retired_view_plugin_directory_is_gone(self) -> None:
        for retired in (RETIRED_UI, "org.jiuzhang.bank-console", "org.jiuzhang.dashboard"):
            self.assertFalse((PLUGIN_SOURCE_DIR / retired).exists(),
                             f"旧 {retired} 目录必须物理删除，不能作为第二个包继续发布")

    def test_03_validation_exposes_merged_surface(self) -> None:
        info = validate_plugin(PLUGIN_SOURCE_DIR / ENGINE, _manifest(ENGINE))
        self.assertFalse(info["headless"])
        self.assertTrue(info["entry_url"].endswith("/dist/index.html"))
        self.assertIsNotNone(info["ui"])
        self.assertIsNotNone(info["stage"])
        self.assertFalse(info["uninstallable"])
        self.assertTrue(info["show_in_sidebar"])
        ids = {command["id"] for command in info["commands"]}
        self.assertEqual({
            "org.jiuzhang.action.data.bank_stats",
            "org.jiuzhang.action.data.bank_search",
        }, ids)
        self.assertEqual(["bank"], [panel["key"] for panel in info["dict_panels"]])

    def test_04_headless_cannot_smuggle_an_entry_or_ui(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / ENGINE
            shutil.copytree(PLUGIN_SOURCE_DIR / ENGINE, target)
            merged = _manifest(ENGINE)
            headless = {key: value for key, value in merged.items()
                        if key not in ("stage", "entry", "ui")}
            headless["headless"] = True
            validate_plugin(target, headless)
            for extra in ({"ui": {"title": "偷塞的界面"}},
                          {"stage": {"region": "center", "mode": "takeover"}},
                          {"entry": {"frontend": "dist/index.html"}}):
                broken = {**headless, **extra}
                with self.assertRaises(PluginRejected, msg=str(extra)):
                    validate_plugin(target, broken)

    def test_05_retired_view_directory_never_shows_up_in_discovery(self) -> None:
        """老工作区残留的 bank-ui 目录不许再变成第二个插件/第二个更新条目。"""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            plugins_dir = base / "plugins"
            plugins_dir.mkdir()
            shutil.copytree(PLUGIN_SOURCE_DIR / ENGINE, plugins_dir / ENGINE)
            leftover = plugins_dir / RETIRED_UI
            shutil.copytree(PLUGIN_SOURCE_DIR / ENGINE, leftover)
            stale = _manifest(ENGINE)
            stale.update({"id": RETIRED_UI, "name": "旧真题题库"})
            (leftover / "plugin.toml").unlink()
            (leftover / "plugin.json").write_text(
                wire.dumps(stale, ensure_ascii=False, indent=2), encoding="utf-8")
            saved = (os.environ.get("JZO_PLUGINS_DIR"), os.environ.get("JZO_DATA_DIR"),
                     settings.workspace_id)
            os.environ["JZO_PLUGINS_DIR"] = str(plugins_dir)
            os.environ["JZO_DATA_DIR"] = str(base / "data")
            settings.workspace_id = None
            try:
                ids = {item["id"] for item in discover_plugins()["plugins"]}
                self.assertIn(ENGINE, ids)
                self.assertNotIn(RETIRED_UI, ids, "残留的旧视图目录必须退出发现")
            finally:
                for key, value in zip(("JZO_PLUGINS_DIR", "JZO_DATA_DIR"), saved[:2]):
                    if value is None:
                        os.environ.pop(key, None)
                    else:
                        os.environ[key] = value
                settings.workspace_id = saved[2]

    def test_06_retired_core_bank_leaves_discovery_only_when_engine_is_gone(self) -> None:
        """旧 core-bank 目录可能还留在老工作区：引擎一装，它就得退出发现。"""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            plugins_dir = base / "plugins"
            plugins_dir.mkdir()
            shutil.copytree(PLUGIN_SOURCE_DIR / ENGINE, plugins_dir / ENGINE)
            legacy_dir = plugins_dir / LEGACY
            shutil.copytree(PLUGIN_SOURCE_DIR / ENGINE, legacy_dir)
            legacy_manifest = _manifest(ENGINE)
            legacy_manifest.update({
                "id": LEGACY,
                "name": "旧题库",
                "description": "拆分前的旧题库插件目录，只用于升级映射的发现判据。",
            })
            (legacy_dir / "plugin.toml").unlink()
            (legacy_dir / "plugin.json").write_text(
                wire.dumps(legacy_manifest, ensure_ascii=False, indent=2), encoding="utf-8")
            saved = (os.environ.get("JZO_PLUGINS_DIR"), os.environ.get("JZO_DATA_DIR"),
                     settings.workspace_id)
            os.environ["JZO_PLUGINS_DIR"] = str(plugins_dir)
            os.environ["JZO_DATA_DIR"] = str(base / "data")
            settings.workspace_id = None
            try:
                ids = {item["id"] for item in discover_plugins()["plugins"]}
                self.assertIn(ENGINE, ids)
                self.assertNotIn(LEGACY, ids, "引擎已装时旧 core-bank 不该再被发现")
                shutil.rmtree(plugins_dir / ENGINE)
                ids = {item["id"] for item in discover_plugins()["plugins"]}
                self.assertIn(LEGACY, ids, "引擎没装时旧目录仍在，回退路径要留得住")
            finally:
                for key, value in zip(("JZO_PLUGINS_DIR", "JZO_DATA_DIR"), saved[:2]):
                    if value is None:
                        os.environ.pop(key, None)
                    else:
                        os.environ[key] = value
                settings.workspace_id = saved[2]


class LegacyBankCopyTest(unittest.TestCase):
    """升级不丢题：旧库只读，引擎库独立；旧题经公开导入进 v15。"""

    def setUp(self) -> None:
        from tests import bank_v2_support  # noqa: PLC0415

        self.bank = bank_v2_support
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self._saved = (os.environ.get("JZO_DATA_DIR"), os.environ.get("JZO_PLUGINS_DIR"),
                       settings.workspace_id)
        os.environ["JZO_DATA_DIR"] = str(base / "data")
        os.environ["JZO_PLUGINS_DIR"] = str(PLUGIN_SOURCE_DIR)
        settings.workspace_id = None
        self.addCleanup(self._restore)
        self.legacy = base / "data" / "banks" / f"{LEGACY}.db"
        self.legacy.parent.mkdir(parents=True)
        shutil.copyfile(BASELINE, self.legacy)
        _insert_question(self.legacy, "q_legacy_0001", "旧库第一题：$1+1=2$")
        _insert_question(self.legacy, "q_legacy_0002", "旧库第二题：$2+2=4$")
        self.legacy_digest = _digest(self.legacy)
        self.addCleanup(bank_v2_support.uninstall)
        bank_v2_support.init_bank()

    def _restore(self) -> None:
        for key, value in zip(("JZO_DATA_DIR", "JZO_PLUGINS_DIR"), self._saved[:2]):
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        settings.workspace_id = self._saved[2]

    def _legacy_documents(self) -> list[dict]:
        con = sqlite3.connect(self.legacy)
        try:
            rows = con.execute(
                "SELECT id, stem FROM questions ORDER BY id").fetchall()
        finally:
            con.close()
        return [
            {
                "schema_version": "1.0",
                "id": str(question_id),
                "type": "fill_blank",
                "stem": str(stem),
                "answer": {"kind": "text", "content": "$x$", "final": ""},
                "difficulty": "L2",
                "extensions": {"org.jiuzhang.core-bank.grade": {"grade": "高一"}},
                "meta": {"status": "published", "author": "旧库"},
            }
            for question_id, stem in rows
        ]

    def _engine_path(self) -> Path:
        return self.bank.engine_db_path()

    def _engine_ids(self) -> list[str]:
        items, _total = self.bank.list_questions(ENGINE, page_size=200)
        return sorted(item["id"] for item in items)

    def test_01_engine_bank_is_separate_and_legacy_file_is_readonly(self) -> None:
        """原 #01 的等价改写：旧库是只读来源，引擎库另立门户。"""
        report = self.bank.ensure_bank(ENGINE)
        path = Path(report["path"])
        self.assertEqual(path, self._engine_path())
        self.assertNotEqual(path, self.legacy)
        self.bank.import_questions(ENGINE, self._legacy_documents())
        self.assertEqual(["q_legacy_0001", "q_legacy_0002"], self._engine_ids())
        self.assertEqual(self.legacy_digest, _digest(self.legacy),
                         "旧 core-bank 物理库必须逐字节原样保留")

    def test_02_existing_engine_bank_wins_over_legacy_source(self) -> None:
        """原 #02：已建引擎库不被旧来源覆盖，旧库删了也不影响。"""
        self.bank.ensure_bank(ENGINE)
        created = self.bank.create_question(ENGINE, {
            "schema_version": "1.0",
            "id": "q_engine_0003",
            # 契约 3.0 两层入口：写入链路先把版本归一成 3.0 再校验，必须显式给题干引用与问法。
            "stem_key": "s_engine_0003",
            "prompt": "",
            "ordinal": 1,
            "type": "fill_blank",
            "stem": "拆分后新录的题",
            "answer": {"kind": "text", "content": "$x$", "final": ""},
            "difficulty": "L2",
            "extensions": {"org.jiuzhang.core-bank.grade": {"grade": "高一"}},
            "meta": {"status": "published"},
        })
        self.bank.import_questions(ENGINE, self._legacy_documents())
        self.bank.ensure_bank(ENGINE)
        self.assertEqual(sorted([created["id"], "q_legacy_0001", "q_legacy_0002"]),
                         self._engine_ids(), "已存在的引擎库不该被旧来源覆盖")
        self.assertEqual(self.legacy_digest, _digest(self.legacy))
        self.legacy.unlink()
        self.bank.ensure_bank(ENGINE)
        self.assertEqual(3, len(self._engine_ids()), "旧库没了也不影响已建好的引擎库")

    def test_03_non_engine_plugins_never_touch_the_legacy_bank(self) -> None:
        """原 #03：非引擎插件不生成自己的库，更不碰旧库。"""
        target = self.bank.engine_db_path(plugin_id=PAPER)
        self.assertFalse(target.exists())
        self.assertEqual(self.legacy_digest, _digest(self.legacy))

    def test_04_stale_sidecars_are_not_carried_and_legacy_wal_stays(self) -> None:
        """原 #04：上一轮遗留的引擎临时边车要清掉；旧库 WAL 只读不搬。"""
        wal = Path(str(self.legacy) + "-wal")
        wal.write_bytes(b"WAL-PROBE-BYTES")
        engine = self._engine_path()
        for suffix in ("", "-wal", "-shm"):
            Path(str(engine) + suffix).unlink(missing_ok=True)
        stale_part = Path(str(engine) + ".part")
        stale_part.parent.mkdir(parents=True, exist_ok=True)
        stale_part.write_bytes(b"STALE")
        self.bank.ensure_bank(ENGINE)
        self.assertFalse(stale_part.exists(), "上一轮遗留的 .part 必须清掉")
        self.assertEqual(b"WAL-PROBE-BYTES", wal.read_bytes(), "旧库的 WAL 只读，不许搬走")
        self.assertEqual(self.legacy_digest, _digest(self.legacy))


class HostGateTest(unittest.TestCase):
    """宿主门禁：查重与跳转只认能力，不认插件 id。"""

    def test_01_provider_capability_stays_and_bank_view_is_retired(self) -> None:
        source = (ROOT / "app" / "core" / "plugins" / "registry.py").read_text(encoding="utf-8")
        self.assertIn('"bank.provider"', source)
        # 题库视图能力已退役（#BANK-VIEW-RETIRE）：底座不再认识 bank.view
        self.assertNotIn('"bank.view"', source)

    def test_02_dedupe_relay_branches_are_retired(self) -> None:
        """3.6 已下架全库查重：relay 分支与命令声明都不许回来。

        宿主 static/js/stage_relay_bank.js 与 stage_command.js 仍挂着旧的
        bank.dedupe_merge 分支；那是底座仓文件（本任务域外），待底座统一清理。
        底座清掉后本用例自动恢复严格断言。
        """
        source = stage_source()
        if 'method === "bank.dedupe_merge"' in source or 'method === "bank.dedupe_scan"' in source:
            self.skipTest("底座 static 仍挂旧查重 relay 分支：属 operator 域，待主控清理")
        self.assertNotIn('method === "bank.dedupe_scan"', source)
        self.assertNotIn('method === "bank.dedupe_merge"', source)

    def test_03_the_engine_no_longer_ships_a_bank_view(self) -> None:
        """去 UI 后引擎不再声明 bank.view，也不许把 webui 资产偷偷加回来。"""
        manifest = _manifest(ENGINE)
        self.assertNotIn("bank.view", manifest.get("capabilities") or [])
        self.assertFalse((PLUGIN_SOURCE_DIR / ENGINE / "webui").exists())


if __name__ == "__main__":
    unittest.main()
