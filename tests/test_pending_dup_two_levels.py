"""文件级 / 跨批两级查重（v14）：止血与治本的回归。

任务卡「查重两级」：

- A 文件级（止血）：同一份原文件（sha256 相同）已经导入过、且那一批还有未审题时，
  stage_ingest 不再建新批，把「原来在哪一批」写进 warnings / skipped；老师点
  【仍要导入】（meta.force_import=true）或把同一文件一次拖两份才放行。
- B 跨批（治本）：初查读别批未审行，只产 reason=pool + peer_batch_id 的候选；
  绝不进 drop_ids / groups / recompute，一键剔除与抽走进池都不碰跨批候选。
- 迁移：v13 → v14 补 batches.source_sha256 与 dedupe_findings.peer_batch_id，
  按原文件副本回填 sha256；重复连接幂等。

运行：.venv/Scripts/python.exe -m unittest tests.test_pending_dup_two_levels
"""

from __future__ import annotations

try:  # 录题后端已迁入插件：把模块名挂回历史路径供断言复用
    from tests import editor_v2_support  # noqa: F401
except ModuleNotFoundError:  # 直接按脚本路径运行时补一次仓库根
    import sys as _sys, pathlib as _path
    _sys.path.insert(0, str(_path.Path(__file__).resolve().parents[1]))
    from tests import editor_v2_support  # noqa: F401

import hashlib
import os
import sqlite3
import sys
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.config import plugin_source_root  # noqa: E402
from app.core import wire  # noqa: E402
from app.core.pending import db  # noqa: E402
from app.core.pending import service  # noqa: E402
from app.core.pending.dedupe import compare  # noqa: E402
from app.core.pending.dedupe import engine as dedupe  # noqa: E402
from app.core.pending.pool import service as pool  # noqa: E402

PLUGIN_SOURCE_DIR = plugin_source_root() or (ROOT / "plugins")
PLUGIN_ID = "org.jiuzhang.bank-engine"
STEM_A = "两级查重题甲：已知 $x^2-5x+6=0$，求它的两个根之和（　　）。"
STEM_B = "两级查重题乙：一个袋里有 3 个红球 2 个白球，任取一球是红球的概率（　　）。"


def _doc(stem: str) -> dict:
    return {
        "type": "single_choice",
        "stem_key": "s_" + uuid.uuid4().hex,
        "prompt": "",
        "stem": stem,
        "difficulty": "L2",
        "options": [
            {"key": "A", "content": "$2$"},
            {"key": "B", "content": "$5$"},
            {"key": "C", "content": "$6$"},
            {"key": "D", "content": "$8$"},
        ],
        "answer": {"kind": "choice", "choice_keys": ["B"], "final": "B"},
    }


def _data_url(text: str) -> str:
    import base64
    return "data:text/markdown;base64," + base64.b64encode(text.encode("utf-8")).decode("ascii")


class WorkspaceCase(unittest.TestCase):
    """隔离临时工作区：中转站库、原文件副本、配图全部落在同一座 tmp 下。"""

    def setUp(self) -> None:
        from app.core.config import settings

        self.settings = settings
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self._saved = (os.environ.get("JZO_DATA_DIR"),
                       os.environ.get("JZO_PLUGINS_DIR"),
                       os.environ.get("JZO_POOL_ADMIT_DISABLED"),
                       settings.workspace_id)
        self.addCleanup(self._restore_env)
        os.environ["JZO_DATA_DIR"] = self.tmp.name
        os.environ["JZO_PLUGINS_DIR"] = str(PLUGIN_SOURCE_DIR)
        os.environ.pop("JZO_POOL_ADMIT_DISABLED", None)
        settings.workspace_id = None
        dedupe._scan_cache.clear()
        self.addCleanup(dedupe._scan_cache.clear)

    def _restore_env(self) -> None:
        for key, value in zip(("JZO_DATA_DIR", "JZO_PLUGINS_DIR",
                               "JZO_POOL_ADMIT_DISABLED"), self._saved[:3]):
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self.settings.workspace_id = self._saved[3]

    def _count_rows(self, batch_id: str | None = None) -> int:
        con = db.connect()
        try:
            if batch_id is None:
                return int(con.execute("SELECT COUNT(*) FROM pending_questions").fetchone()[0])
            return int(con.execute(
                "SELECT COUNT(*) FROM pending_questions WHERE batch_id = ?",
                (batch_id,)).fetchone()[0])
        finally:
            con.close()


class FileLevelDuplicateTest(WorkspaceCase):
    """A 文件级查重：同 sha 且仍有未审题 → 不建新批，但老师有明确出路。"""

    def _stage(self, name: str, text: str, **kwargs):
        from app.core.ingest import service as ingest
        return ingest.stage_ingest(
            [{"name": name, "data_url": _data_url(text)}], **kwargs)

    def test_01_same_file_twice_second_builds_nothing(self) -> None:
        first = self._stage("卷子.md", "# 1. 求 x")
        self.assertEqual(len(first["batch_ids"]), 1)
        batch_id = first["batch_id"]
        self.assertEqual(first["skipped"], [])
        second = self._stage("卷子.md", "# 1. 求 x")
        self.assertEqual(second["batch_ids"], [], "第二次不许再建批")
        self.assertEqual(second["batch_id"], "")
        self.assertEqual(len(second["skipped"]), 1)
        entry = second["skipped"][0]
        self.assertEqual(entry["name"], "卷子.md")
        self.assertEqual(entry["batch_id"], batch_id)
        self.assertEqual(entry["reason"], "source_duplicate")
        self.assertTrue(any(batch_id in text for text in second["warnings"]),
                        msg=str(second["warnings"]))
        self.assertEqual(self._count_rows(), 1, "池子里不许冒出重复的占位题")

    def test_02_force_import_meta_allows_rebatch(self) -> None:
        first = self._stage("卷子.md", "# 1. 求 x")
        from app.core.ingest import service as ingest
        forced = ingest.stage_ingest([{
            "name": "卷子.md", "data_url": _data_url("# 1. 求 x"),
            "meta": {"force_import": True, "subject": "数学"},
        }])
        self.assertEqual(len(forced["batch_ids"]), 1)
        self.assertNotEqual(forced["batch_id"], first["batch_id"])
        self.assertEqual(forced["skipped"], [])
        # 私有标记不许漏进这一批的公共元数据。
        card = forced["batch"]
        self.assertNotIn("force_import", card.get("meta") or {})

    def test_03_same_request_second_copy_is_the_way_out(self) -> None:
        first = self._stage("卷子.md", "# 1. 求 x")
        from app.core.ingest import service as ingest
        payload = {"name": "卷子.md", "data_url": _data_url("# 1. 求 x")}
        staged = ingest.stage_ingest([dict(payload), dict(payload)])
        self.assertEqual(len(staged["batch_ids"]), 1,
                         "第一份跳过、第二份按「仍要导入」放行，只多一批")
        self.assertNotEqual(staged["batch_id"], first["batch_id"])
        self.assertEqual(len(staged["skipped"]), 1)
        self.assertTrue(any("同一份文件" in text for text in staged["warnings"]),
                        msg=str(staged["warnings"]))
        self.assertEqual(self._count_rows(), 2)

    def test_04_completed_batch_blocks_reimport_until_forced(self) -> None:
        """已录完的历史批次同样算「已经录过」：默认拦下，确需重录走【仍要导入】。"""
        first = self._stage("卷子.md", "# 1. 求 x")
        con = db.connect()
        try:
            con.execute("DELETE FROM pending_questions WHERE batch_id = ?",
                        (first["batch_id"],))
            con.execute(
                "UPDATE batches SET approved_json = ? WHERE batch_id = ?",
                ('[{"question_id": "q_approved01"}]', first["batch_id"]),
            )
            con.commit()
        finally:
            con.close()
        second = self._stage("卷子.md", "# 1. 求 x")
        self.assertEqual(second["batch_ids"], [], "已录完的同一份卷子不该再建批")
        self.assertEqual(len(second["skipped"]), 1)
        entry = second["skipped"][0]
        self.assertTrue(entry.get("done"))
        self.assertEqual(entry.get("approved_count"), 1)
        self.assertEqual(entry.get("batch_id"), first["batch_id"])
        self.assertTrue(any("已经录过" in text for text in second["warnings"]),
                        msg=str(second["warnings"]))
        forced = self._stage("卷子.md", "# 1. 求 x", force=True)
        self.assertEqual(len(forced["batch_ids"]), 1, "显式【仍要导入】仍可重录")
        self.assertNotEqual(forced["batch_id"], first["batch_id"])

    def test_05_backfill_and_alter_path_migrate_v13_to_v14(self) -> None:
        source = Path(self.tmp.name) / "pending_sources" / "20260101-000000_abc_卷.md"
        source.parent.mkdir(parents=True, exist_ok=True)
        raw = "# 1. 求 x".encode("utf-8")
        source.write_bytes(raw)
        expected = hashlib.sha256(raw).hexdigest()
        path = db.pending_db_path()
        con = sqlite3.connect(path)
        try:
            con.executescript(
                """
                CREATE TABLE batches (
                    batch_id TEXT PRIMARY KEY, label TEXT NOT NULL,
                    created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
                    source_backup TEXT NOT NULL DEFAULT '',
                    source_name TEXT NOT NULL DEFAULT '',
                    meta_json TEXT NOT NULL DEFAULT '{}',
                    approved_json TEXT NOT NULL DEFAULT '[]',
                    total INTEGER NOT NULL DEFAULT 0,
                    pending_count INTEGER NOT NULL DEFAULT 0,
                    assets_json TEXT NOT NULL DEFAULT '[]',
                    page_assets_json TEXT NOT NULL DEFAULT '[]',
                    scan_batch INTEGER NOT NULL DEFAULT 0,
                    route_json TEXT NOT NULL DEFAULT '{}'
                );
                CREATE TABLE dedupe_findings (
                    batch_id TEXT NOT NULL, item_id TEXT NOT NULL,
                    reason TEXT NOT NULL, keep_id TEXT NOT NULL DEFAULT '',
                    existing_id TEXT NOT NULL DEFAULT '', level TEXT NOT NULL,
                    percent INTEGER NOT NULL DEFAULT 0,
                    similarity REAL NOT NULL DEFAULT 0,
                    fingerprint TEXT NOT NULL DEFAULT '',
                    signals_json TEXT NOT NULL DEFAULT '[]',
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (batch_id, item_id)
                );
                PRAGMA user_version = 13;
                """
            )
            con.execute(
                "INSERT INTO batches (batch_id, label, created_at, updated_at,"
                " source_backup, source_name) VALUES (?,?,?,?,?,?)",
                ("B-001", "旧批", "2026-01-01T00:00:00+08:00",
                 "2026-01-01T00:00:00+08:00",
                 "pending_sources/" + source.name, "卷.md"))
            con.execute(
                "INSERT INTO batches (batch_id, label, created_at, updated_at,"
                " source_backup, source_name) VALUES (?,?,?,?,?,?)",
                ("B-002", "多文件旧批", "2026-01-02T00:00:00+08:00",
                 "2026-01-02T00:00:00+08:00",
                 '["pending_sources/' + source.name + '","pending_sources/x.md"]',
                 "多份.md"))
            con.commit()
        finally:
            con.close()

        con = db.connect()
        con.close()
        con = sqlite3.connect(path)
        try:
            self.assertEqual(con.execute("PRAGMA user_version").fetchone()[0], 14)
            columns = {row[1] for row in con.execute("PRAGMA table_info(batches)")}
            self.assertIn("source_sha256", columns)
            findings = {row[1] for row in con.execute("PRAGMA table_info(dedupe_findings)")}
            self.assertIn("peer_batch_id", findings)
            values = dict(con.execute(
                "SELECT batch_id, source_sha256 FROM batches").fetchall())
        finally:
            con.close()
        self.assertEqual(values["B-001"], expected, "单文件批次要回填 sha256")
        self.assertEqual(values["B-002"], "", "多文件批次说不清是哪一份，留空")
        # 幂等：再连一次，一个字节都不该变。
        con = db.connect()
        con.close()
        con = sqlite3.connect(path)
        try:
            again = dict(con.execute(
                "SELECT batch_id, source_sha256 FROM batches").fetchall())
            self.assertEqual(again, values)
        finally:
            con.close()


class CrossBatchCandidateTest(WorkspaceCase):
    """B 跨批候选：只提示、带 peer_batch_id，绝不进剔除。"""

    def _draft(self, *docs: dict) -> dict:
        # origin=ingest + 不传 batch_id：不挂后台初查线程，本模块自己调 warm_batch_scan。
        return service.save_draft([{"question": doc} for doc in docs], origin="ingest")

    def _scan(self, batch_id: str) -> dict:
        with mock.patch.object(dedupe.bankscan, "bank_row_page",
                               return_value=([], 0)):
            dedupe.warm_batch_scan(batch_id, "")
        return dedupe.scan_state(batch_id)

    def _ids(self, batch_id: str) -> list[str]:
        con = db.connect()
        try:
            return [str(row["id"]) for row in con.execute(
                "SELECT id FROM pending_questions WHERE batch_id = ? ORDER BY seq ASC",
                (batch_id,))]
        finally:
            con.close()

    def test_01_pool_candidate_has_peer_and_is_not_dropped(self) -> None:
        a = self._draft(_doc(STEM_A), _doc(STEM_B))
        b = self._draft(_doc(STEM_A))
        a_id, b_id = a["batch_id"], b["batch_id"]
        a_first = self._ids(a_id)[0]
        state = self._scan(a_id)
        self.assertEqual(state["status"], "done")
        pooled = [item for item in state["candidates"] if item["reason"] == "pool"]
        self.assertEqual(len(pooled), 1, msg=str(state["candidates"]))
        hit = pooled[0]
        self.assertEqual(hit["item_id"], a_first)
        self.assertEqual(hit["peer_batch_id"], b_id)
        self.assertEqual(hit["level"], "certain")
        self.assertEqual(hit["existing_id"], "", "跨批候选不许冒充主库命中")
        self.assertEqual(state["pool_redundant"], 1)
        self.assertNotIn(hit["item_id"], self._ids(b_id), "候选不是删除，别批题还在")

        # 一键剔除的 dry-run 仍只有本批：跨批题号一个都不许进 drop_ids。
        plan = dedupe.batch_duplicate_groups(a_id, "", main_rows=[])
        self.assertEqual(plan["drop_ids"], [])
        for item_id in [a_first, *self._ids(b_id)]:
            self.assertNotIn(item_id, plan["drop_ids"])

        # 抽走进池只认 reason=bank：跨批候选一条都不许搬。
        before = self._count_rows()
        outcome = pool.admit_from_scan(a_id, provider_id="", state=state)
        self.assertEqual(outcome["admitted"], 0)
        self.assertEqual(outcome["evicted"], 0)
        self.assertEqual(self._count_rows(), before, "抽走链不许碰跨批候选")

    def test_02_reason_pool_survives_restart(self) -> None:
        a = self._draft(_doc(STEM_A))
        b = self._draft(_doc(STEM_A))
        a_id = a["batch_id"]
        self._scan(a_id)
        dedupe._scan_cache.clear()          # ＝底座重启
        state = dedupe.scan_state(a_id)
        pooled = [item for item in state["candidates"] if item["reason"] == "pool"]
        self.assertEqual(len(pooled), 1)
        self.assertEqual(pooled[0]["peer_batch_id"], b["batch_id"],
                         "peer_batch_id 必须跨重启可读")
        self.assertEqual(state["pool_redundant"], 1)

    def test_03_collect_candidates_pool_reason(self) -> None:
        def row(item_id: str, document: dict, seq: int, batch_id: str = "") -> dict:
            data = {
                "id": item_id,
                "doc_json": wire.dumps(document, ensure_ascii=False),
                "assets_json": "[]",
                "seq": seq,
            }
            if batch_id:
                data["batch_id"] = batch_id
            return data

        own = [row("p_" + uuid.uuid4().hex[:8], _doc(STEM_A), 1)]
        peer = [row("p_" + uuid.uuid4().hex[:8], _doc(STEM_A), 1, "B-040")]
        found = dedupe.collect_candidates(own, [], peer_rows=peer)
        hits = [item for item in found["candidates"] if item["reason"] == "pool"]
        self.assertEqual(len(hits), 1, msg=str(found["candidates"]))
        self.assertEqual(hits[0]["peer_batch_id"], "B-040")
        self.assertEqual(hits[0]["level"], "certain")
        self.assertEqual(found["drop_ids"], [], "collect 的 drop_ids 只看本批")
        self.assertEqual(found["recompute"], [])
        self.assertEqual(found["peer_mode"], "full")
        self.assertEqual(found["peer_scanned"], 1)

    def test_04_over_limit_falls_back_to_fingerprints(self) -> None:
        def row(item_id: str, document: dict, seq: int, batch_id: str) -> dict:
            return {
                "id": item_id,
                "batch_id": batch_id,
                "doc_json": wire.dumps(document, ensure_ascii=False),
                "assets_json": "[]",
                "seq": seq,
            }

        own_doc = _doc(STEM_A)
        own = [compare._candidate_entry(row("p_" + uuid.uuid4().hex[:8], own_doc, 1, "B-001"))]
        near = compare._candidate_entry(row("p_" + uuid.uuid4().hex[:8], _doc(STEM_B), 1, "B-002"))
        exact = compare._candidate_entry(row("p_" + uuid.uuid4().hex[:8], _doc(STEM_A), 1, "B-003"))
        own_fingerprint = compare._fingerprint(
            compare._text_key(own_doc.get("type"), own_doc.get("stem"), own_doc.get("options")), [])
        with mock.patch.object(compare, "PEER_FULL_COMPARE_LIMIT", 2):
            result = compare.peer_pool_candidates(
                {}, own, {own[0]["id"]: own_fingerprint},
                [{"id": near["id"], "batch_id": "B-002",
                  "doc_json": wire.dumps(_doc(STEM_B), ensure_ascii=False),
                  "assets_json": "[]", "seq": 1},
                 {"id": exact["id"], "batch_id": "B-003",
                  "doc_json": wire.dumps(_doc(STEM_A), ensure_ascii=False),
                  "assets_json": "[]", "seq": 1}],
                limit="loose")
        self.assertEqual(result["mode"], "fingerprint")
        # 全量档被关掉后，只有指纹全等那一对还能报出来。
        self.assertEqual(set(result["candidates"]), {own[0]["id"]})
        self.assertEqual(result["candidates"][own[0]["id"]]["peer_batch_id"], "B-003")


if __name__ == "__main__":
    unittest.main()
