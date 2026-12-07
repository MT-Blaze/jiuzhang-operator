"""题库引擎 v2 兼容面契约：旧 ``/api/bank/*`` 与 ``/api/basket`` 落到插件引擎。

钉六条：
- v15 结构幂等：重复 ``ensure_bank`` 不改版本、不丢字典计数；
- 契约 2.0 扩展字段（含 ``unit_pending`` / ``formula_pending``）逐字节往返；
- 状态与修订号随题保存，删题是墓碑而非物理删除；
- 看板、热力图、导入导出与大纲教材都从同一座库读，空库如实报 0；
- HTTP 题篮与待审入库都走活跃 provider；
- 插件缺席时底座照常起，题库读接口回 503 而不是 500。

运行：``.venv/Scripts/python.exe -m unittest tests.test_bank_engine_compat``
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from app.core.config import settings
from tests import bank_v2_support
from tests import bank_v2_support as bank

ROOT = Path(__file__).resolve().parents[1]
PLUGIN_ID = bank_v2_support.PLUGIN_ID
TOKEN = "bank-engine-compat-token"


def _doc(stem: str = "兼容面探针题：已知 $x+1=2$，求 $x$。") -> dict:
    # 契约 3.0：题干/问法两层，根上必须给 stem_key 与 prompt；按正文派生稳定键，
    # 保证同一用例里多道题的题干互不共用（同 stem_key 会被判成同题干的第二问法）。
    return {
        "type": "single_choice",
        "stem_key": "s_" + hashlib.sha1(stem.encode("utf-8")).hexdigest()[:16],
        "prompt": "",
        "stem": stem,
        "difficulty": "L2",
        "options": [
            {"key": "A", "content": "$1$"},
            {"key": "B", "content": "$2$"},
            {"key": "C", "content": "$3$"},
            {"key": "D", "content": "$4$"},
        ],
        "answer": {"kind": "choice", "choice_keys": ["A"], "final": "A"},
        "solution": "移项得 $x=1$。",
    }


class _EngineCase(unittest.TestCase):
    """一套临时工作区 + 一支真插件引擎；每条用例结束清掉登记能力。"""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self._saved = (settings.workspace_id, os.environ.get("JZO_DATA_DIR"),
                       os.environ.get("JZO_PLUGINS_DIR"))
        os.environ["JZO_DATA_DIR"] = self.tmp.name
        os.environ["JZO_PLUGINS_DIR"] = str(bank_v2_support.plugin_source_dir())
        settings.workspace_id = None
        self.addCleanup(self._restore)
        self.service = bank_v2_support.install()
        self.addCleanup(bank_v2_support.uninstall)
        self.db_path = bank_v2_support.engine_db_path()

    def _restore(self) -> None:
        workspace_id, data_dir, plugins = self._saved
        settings.workspace_id = workspace_id
        for key, value in (("JZO_DATA_DIR", data_dir), ("JZO_PLUGINS_DIR", plugins)):
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    def _create(self, document: dict | None = None, **kwargs):
        return bank.create_question(PLUGIN_ID, document or _doc(), **kwargs)


class SchemaVersionTest(_EngineCase):
    def test_current_schema_is_idempotent_and_keeps_dictionary_rows(self) -> None:
        first = bank.ensure_bank(PLUGIN_ID)
        con = sqlite3.connect(self.db_path)
        try:
            version = int(con.execute("PRAGMA user_version").fetchone()[0])
            counts = {
                table: int(con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
                for table in ("dim_knowledge_points", "dim_textbook_chapters",
                              "dim_exam_points", "dim_textbooks", "dim_schools")
            }
        finally:
            con.close()
        self.assertEqual(25, version, "v25：百强中学并入建库种子")
        self.assertFalse(first["created"])
        self.assertGreater(counts["dim_textbooks"], 0)

        second = bank.ensure_bank(PLUGIN_ID)
        self.assertFalse(second["created"])
        con = sqlite3.connect(self.db_path)
        try:
            self.assertEqual(25, int(con.execute("PRAGMA user_version").fetchone()[0]))
            for table, expected in counts.items():
                actual = int(con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
                self.assertEqual(expected, actual, table)
        finally:
            con.close()


class ExtensionRoundTripTest(_EngineCase):
    def test_editor_pending_extensions_round_trip_without_json_columns(self) -> None:
        document = _doc("扩展字段往返题：$a^2+b^2=c^2$。")
        document["extensions"] = {
            "org.jiuzhang.editor": {
                "formula_pending": True,
                "unit_pending": [
                    {"unit": "cm", "raw": "厘米"},
                    {"unit": "m^2", "raw": "平方米"},
                ],
            },
            "com.example.deep": {"flag": False, "items": [1, "二", None]},
        }
        created = self._create(document)
        loaded = bank.get_question(PLUGIN_ID, created["id"])
        loaded_ext = loaded["extensions"]
        # 调用方的扩展命名空间必须逐字节原样往返。
        for namespace, value in document["extensions"].items():
            self.assertEqual(value, loaded_ext.get(namespace), namespace)
        # v18：引擎把自己推导出的模块/引用次数/题源放在独立命名空间回显（不落库）。
        # v19 删掉 exams.volume_code 后，引擎不再回显册次。
        engine_meta = loaded_ext["org.jiuzhang.bank-engine"]
        self.assertEqual("", engine_meta["module_code"])
        self.assertNotIn("volume_code", engine_meta)
        self.assertEqual(0, engine_meta["usage_count"])
        self.assertEqual("self_made", engine_meta["source_kind"])
        # 同一题再写一次普通字段，扩展必须原样保留
        updated = bank.update_question(PLUGIN_ID, created["id"],
                                       {"stem": document["stem"] + "（改）"})
        updated_ext = updated["extensions"]
        for namespace, value in document["extensions"].items():
            self.assertEqual(value, updated_ext.get(namespace), namespace)
        self.assertIn("org.jiuzhang.bank-engine", updated_ext)


class StatusRevisionTombstoneTest(_EngineCase):
    def test_revision_bumps_and_delete_is_a_tombstone(self) -> None:
        created = self._create(_doc("墓碑题：$2x=4$。"))
        self.assertEqual("published", created["meta"]["status"])
        self.assertEqual(1, created["meta"]["revision"])

        updated = bank.update_question(PLUGIN_ID, created["id"],
                                       {"stem": "墓碑题改：$2x=4$，求 $x$。"})
        self.assertEqual(2, updated["meta"]["revision"])

        bank.delete_question(PLUGIN_ID, created["id"])
        with self.assertRaises(bank.BankNotFound):
            bank.get_question(PLUGIN_ID, created["id"])
        items, total = bank.list_questions(PLUGIN_ID)
        self.assertEqual(0, total)
        self.assertEqual([], items)

        con = sqlite3.connect(self.db_path)
        try:
            row = con.execute(
                "SELECT deleted_at, revision FROM questions WHERE id = ?",
                (created["id"],),
            ).fetchone()
        finally:
            con.close()
        self.assertIsNotNone(row, "删题留行，ID 不许复用")
        self.assertTrue(str(row[0] or ""))
        self.assertEqual(2, int(row[1]))


class TaxonomyRoundTripTest(_EngineCase):
    """考点/知识点回显与编辑保护：名称回显、缺键保留、空数组清空、导入对称。"""

    def _points(self) -> tuple[str, str, str, str]:
        con = sqlite3.connect(self.db_path)
        try:
            # 2026-12-04 干净发版后考点种子为空：夹具自建一条数学考点，
            # 继续覆盖「v18 停写不停读」的旧考点回显路径。
            con.execute(
                "INSERT OR IGNORE INTO dim_exam_points "
                "(id, name, code, sort_order, subject_id) "
                "SELECT 90000001, '契约考点', 'tp_contract0001', 1, id "
                "FROM dict_subjects WHERE code = 'mathematics'"
            )
            # v21 起知识点种子作废（空表）：同样自建一条数学知识点，保住回显路径。
            con.execute(
                "INSERT OR IGNORE INTO dim_knowledge_points "
                "(id, code, name, sort_order, subject_id, parent_id) "
                "SELECT 90000002, 'kp_contract0001', '契约知识点', 1, id, NULL "
                "FROM dict_subjects WHERE code = 'mathematics'"
            )
            con.commit()
            row = con.execute(
                "SELECT ep.code, ep.name, kp.code, kp.name "
                "FROM dim_exam_points ep JOIN dim_knowledge_points kp "
                "ON kp.subject_id = ep.subject_id LIMIT 1"
            ).fetchone()
        finally:
            con.close()
        self.assertIsNotNone(row, "夹具库必须同时有同科考点与知识点")
        return tuple(str(item) for item in row)

    def test_echo_names_and_update_without_taxonomy_keeps_relations(self) -> None:
        exam_code, _, knowledge_code, knowledge_name = self._points()
        document = _doc("考点知识点回显题：$x^2=1$。")
        document["taxonomy"] = {
            "exam_point_ids": [exam_code],
            "knowledge_point_ids": [knowledge_code],
        }
        created = self._create(document)
        # v18 新设计：录入不再写 question_exam_map（考点台账降级只读），
        # 新建题不要求考点回显；知识点关系照旧写入并回显。
        con = sqlite3.connect(self.db_path)
        try:
            self.assertEqual(
                0,
                con.execute(
                    "SELECT COUNT(*) FROM question_exam_map WHERE question_id = ?",
                    (created["id"],),
                ).fetchone()[0],
            )
        finally:
            con.close()
        loaded = bank.get_question(PLUGIN_ID, created["id"])
        taxonomy = loaded["taxonomy"]
        self.assertNotIn("exam_point_ids", taxonomy)
        self.assertEqual([knowledge_code], taxonomy["knowledge_point_ids"])
        self.assertEqual({knowledge_code: knowledge_name}, taxonomy["knowledge_names"])

        # 只改题干：文档没提 taxonomy，知识点关系必须原样保留。
        updated = bank.update_question(
            PLUGIN_ID, created["id"], {"stem": "考点知识点回显题改：$x^2=1$。"}
        )
        self.assertNotIn("exam_point_ids", updated["taxonomy"])
        self.assertEqual([knowledge_code], updated["taxonomy"]["knowledge_point_ids"])

        # 只清知识点：键在但空数组 = 明确清空，不误伤别的字段。
        cleared = bank.update_question(
            PLUGIN_ID, created["id"], {"taxonomy": {"knowledge_point_ids": []}}
        )
        cleared_taxonomy = cleared.get("taxonomy") or {}
        self.assertIn(cleared_taxonomy.get("knowledge_point_ids"), (None, []))
        self.assertNotIn("exam_point_ids", cleared_taxonomy)

    def test_export_import_restores_knowledge_and_accepts_legacy_exam_fields(self) -> None:
        exam_code, _, knowledge_code, _ = self._points()
        document = _doc("导入导出考点知识点题：$\\sqrt2$。")
        document["taxonomy"] = {
            "exam_point_ids": [exam_code],
            "knowledge_point_ids": [knowledge_code],
        }
        created = self._create(document)
        exported = bank.export_documents(PLUGIN_ID)
        self.assertEqual(
            [knowledge_code], exported[0]["taxonomy"]["knowledge_point_ids"]
        )
        # v18 停写考点：新建题的导出文档不再带 exam_point_ids。
        self.assertNotIn("exam_point_ids", exported[0]["taxonomy"])

        # 清知识点后用导出的文档整题导回：知识点要回来。
        bank.update_question(
            PLUGIN_ID, created["id"], {"taxonomy": {"knowledge_point_ids": []}}
        )
        report = bank.import_questions(PLUGIN_ID, exported, mode="upsert")
        self.assertEqual(0, report["dropped_knowledge"])
        restored = bank.get_question(PLUGIN_ID, created["id"])
        self.assertEqual([knowledge_code], restored["taxonomy"]["knowledge_point_ids"])

        # 旧文档的 topic_ids / exam_direction_ids 仍被接受（不报错），不误删知识点。
        legacy = json.loads(json.dumps(exported))
        legacy[0]["taxonomy"].pop("exam_point_ids", None)
        legacy[0]["taxonomy"]["exam_direction_ids"] = [exam_code]
        legacy[0]["taxonomy"].pop("knowledge_point_ids", None)
        bank.import_questions(PLUGIN_ID, legacy, mode="upsert")
        restored = bank.get_question(PLUGIN_ID, created["id"])
        self.assertEqual([knowledge_code], restored["taxonomy"]["knowledge_point_ids"])

    def test_legacy_question_exam_map_rows_are_still_read_back(self) -> None:
        """v18 停写不停读：旧库遗留的考点行仍能从真表读回并随导出带回。"""
        exam_code, exam_name, knowledge_code, _ = self._points()
        document = _doc("旧考点行回读题：$x-1=0$。")
        document["taxonomy"] = {"knowledge_point_ids": [knowledge_code]}
        created = self._create(document)
        con = sqlite3.connect(self.db_path)
        try:
            exam_point_id = con.execute(
                "SELECT id FROM dim_exam_points WHERE code = ?", (exam_code,)
            ).fetchone()[0]
            con.execute(
                "INSERT INTO question_exam_map (question_id, exam_point_id) VALUES (?, ?)",
                (created["id"], int(exam_point_id)),
            )
            con.commit()
        finally:
            con.close()
        loaded = bank.get_question(PLUGIN_ID, created["id"])
        taxonomy = loaded["taxonomy"]
        self.assertEqual([exam_code], taxonomy["exam_point_ids"])
        self.assertEqual({exam_code: exam_name}, taxonomy["exam_point_names"])
        self.assertEqual([knowledge_code], taxonomy["knowledge_point_ids"])

        exported = bank.export_documents(PLUGIN_ID)
        self.assertEqual([exam_code], exported[0]["taxonomy"]["exam_point_ids"])

class DashboardAndTransferTest(_EngineCase):
    def test_dashboard_and_heatmap_share_the_engine_counts(self) -> None:
        self._create(_doc("看板题一：$1+1=2$。"))
        self._create(_doc("看板题二：$2+2=4$。"))
        stats = bank.dashboard_stats(PLUGIN_ID)
        self.assertEqual(2, stats["total_questions"])
        self.assertEqual(2, stats["today_added"])
        heat = bank.daily_counts(PLUGIN_ID, days=7)
        self.assertEqual(7, len(heat))
        self.assertEqual(2, sum(item["count"] for item in heat))

    def test_export_and_import_round_trip(self) -> None:
        document = _doc("导入导出题：$\\dfrac12+\\dfrac12=1$。")
        created = self._create(document)
        exported = bank.export_documents(PLUGIN_ID)
        self.assertEqual([created["id"]], [item["id"] for item in exported])
        self.assertEqual(document["stem"], exported[0]["stem"])

        report = bank.import_questions(PLUGIN_ID, exported, mode="skip")
        self.assertEqual(1, report["total"])
        self.assertEqual(0, report["imported"])
        self.assertEqual(1, report["skipped"])
        self.assertEqual(0, report["dropped_topics"])

    def test_textbooks_and_outline_are_not_empty(self) -> None:
        books = bank.textbooks(PLUGIN_ID)
        self.assertTrue(books)
        self.assertTrue(any(item.get("is_default") for item in books))
        topics = bank.topics(PLUGIN_ID)
        self.assertIsInstance(topics, list)
        self.assertTrue(topics)


class _HttpCase(unittest.TestCase):
    plugin = True

    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = tempfile.TemporaryDirectory()
        root = Path(cls.tmp.name)
        cls.data_dir = root / "data"
        cls.plugins_dir = root / "plugins"
        cls.data_dir.mkdir(parents=True, exist_ok=True)
        cls.plugins_dir.mkdir(parents=True, exist_ok=True)
        if cls.plugin:
            source = bank_v2_support.plugin_source_dir() / PLUGIN_ID
            if not source.is_dir():
                raise unittest.SkipTest(f"找不到插件源码：{source}")
            # 待审路由已随录题后端迁入 editor 插件，真机进程也要把它装上。
            bank_v2_support.prepare_plugins_dir(cls.plugins_dir)
        cls.port = _free_port()
        env = os.environ.copy()
        env["JZO_DATA_DIR"] = str(cls.data_dir)
        env["JZO_PLUGINS_DIR"] = str(cls.plugins_dir)
        env["JZO_LOCAL_TOKEN"] = TOKEN
        env["JZO_POOL_ADMIT_DISABLED"] = "1"
        cls.process = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1",
             "--port", str(cls.port), "--log-level", "warning"],
            cwd=str(ROOT), env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        )
        cls.base = f"http://127.0.0.1:{cls.port}"
        deadline = time.time() + 30
        while time.time() < deadline:
            if cls.process.poll() is not None:
                output = cls.process.stdout.read() if cls.process.stdout else ""
                raise RuntimeError("服务提前退出：\n" + output)
            try:
                with urllib.request.urlopen(cls.base + "/healthz", timeout=0.5) as response:
                    if response.status == 200:
                        return
            except (urllib.error.URLError, TimeoutError, ConnectionError):
                time.sleep(0.1)
        raise RuntimeError("服务未在 30 秒内就绪")

    @classmethod
    def tearDownClass(cls) -> None:
        cls.process.terminate()
        try:
            cls.process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            cls.process.kill()
        if cls.process.stdout is not None:
            cls.process.stdout.close()
        cls.tmp.cleanup()

    def _request(self, path: str, method: str = "GET",
                 body: dict | None = None) -> tuple[int, object]:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
        request = urllib.request.Request(self.base + path, data=data, method=method)
        request.add_header("Accept", "application/json")
        if data is not None:
            request.add_header("Content-Type", "application/json")
            request.add_header("X-JZO-Token", TOKEN)
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                raw = response.read()
                return response.status, (json.loads(raw.decode("utf-8")) if raw else None)
        except urllib.error.HTTPError as error:
            raw = error.read()
            return error.code, (json.loads(raw.decode("utf-8")) if raw else None)


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class InstalledHttpTest(_HttpCase):
    def test_bank_routes_and_basket_use_the_engine(self) -> None:
        status, books = self._request("/api/bank/textbooks")
        self.assertEqual(200, status, books)
        self.assertTrue(books["items"])
        status, stats = self._request("/api/bank/dashboard/stats")
        self.assertEqual(200, status, stats)
        self.assertEqual(0, stats["total_questions"])

        status, basket = self._request("/api/basket", "POST", {"plugin_id": PLUGIN_ID, "ids": []})
        self.assertEqual(400, status, "空 ids 必须 400，不能 500")
        status, basket = self._request("/api/basket")
        self.assertEqual(200, status, basket)
        self.assertEqual(0, basket["total"])

    def test_pending_approve_writes_through_the_provider(self) -> None:
        status, created = self._request(
            "/api/pending/batches", "POST",
            {"questions": [{"question": _doc("待审入库探针：$3x=9$。")}],
             "origin": "bank-engine-compat"},
        )
        self.assertEqual(201, status, created)
        pending_id = created["saved_ids"][0]
        status, approved = self._request(f"/api/pending/items/{pending_id}/approve", "POST", {})
        self.assertEqual(200, status, approved)

        status, listing = self._request(f"/api/bank/plugins/{PLUGIN_ID}/questions")
        self.assertEqual(200, status, listing)
        self.assertEqual(1, listing["total"])
        self.assertEqual("待审入库探针：$3x=9$。", listing["items"][0]["stem"])


class MissingPluginHttpTest(_HttpCase):
    plugin = False

    def test_bank_reads_are_gone_not_500(self) -> None:
        self.assertEqual(200, self._request("/healthz")[0])
        for path in ("/api/bank/textbooks", "/api/bank/dashboard/stats",
                     f"/api/bank/plugins/{PLUGIN_ID}/questions"):
            status, body = self._request(path)
            self.assertIn(status, (404, 503), (path, body))
        status, _ = self._request("/api/bank/provider")
        self.assertIn(status, (404, 503))
        status, basket = self._request("/api/basket")
        self.assertIn(status, (404, 503), basket)


if __name__ == "__main__":
    unittest.main()
