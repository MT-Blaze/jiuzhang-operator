"""查重分批扫描（任务卡「查重加分页 / 增量指纹」）的功能验证。

运行：.venv/Scripts/python.exe -m unittest tests.test_pending_dedupe_batched

**为什么单开一个模块**：这一批改动把初查从「整库一次性内存分组」换成「按页读 + 断点
游标 + 增量指纹」，判据面与 test_pending_dedupe_scan（结论形状）、
test_pending_dedupe_candidates（纯函数候选层）不重叠。这里只钉四件事，全部小数据：

- **分批**：20 道主库题、每批 5 行 → 4 批；日志与状态里看得见 done/total 与批次号；
- **续扫**：第 2 批落完检查点后中断，下一次从游标（page=2）接着扫，候选不丢；
- **增量**：改 1 道题 → 只重算 1 道（text_keys_recomputed == 1）；
- **分页**：list_pool(limit/offset) 与 HTTP 接口同口径，total 是过滤后的总条数。

时序纪律：本模块把 save_draft 的后台初查线程换成只登记不启动的替身（与
test_pending_dedupe_candidates 同一手法），什么时候扫、扫到哪一步全由用例说了算，
不用 sleep 赌时序。
"""

from __future__ import annotations

try:  # 录题后端已迁入插件：把模块名挂回历史路径供断言复用
    from tests import editor_v2_support  # noqa: F401
except ModuleNotFoundError:  # 直接按脚本路径运行时补一次仓库根
    import sys as _sys, pathlib as _path
    _sys.path.insert(0, str(_path.Path(__file__).resolve().parents[1]))
    from tests import editor_v2_support  # noqa: F401

import os
import sys
import tempfile
import threading
import unittest
import uuid
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.config import plugin_source_root  # noqa: E402
from app.core import wire  # noqa: E402

PLUGIN_SOURCE_DIR = plugin_source_root() or (ROOT / "plugins")
PLUGIN_ID = "org.jiuzhang.bank-engine"
STAMP = "2026-01-15T09:00:00+08:00"
BATCH_SIZE = 5
BANK_SIZE = 20

STEM_A = "分批口径题甲：已知 $f(x)=x^2-5x+6$，求它的零点个数（　　）。"
STEM_B = "分批口径题乙：在三角形 $ABC$ 中已知 $AB=3$、$AC=4$，求角 $A$ 的大小。"


def _doc(stem: str) -> dict:
    """一道合契约的选择题：只换题干就能造出「指纹相同 / 不同」两种料。"""
    return {
        "type": "single_choice",
        "stem_key": "s_" + uuid.uuid4().hex,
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
        "solution": "由 $x^2-5x+6=0$ 得 $x=2$ 或 $x=3$，共两个零点。",
    }


class _IdleThread:
    """只登记不启动的线程替身：后台初查由用例显式触发。"""

    def __init__(self, target=None, args=(), kwargs=None, name=None, daemon=None) -> None:
        self.target, self.args, self.kwargs = target, tuple(args), kwargs or {}
        self.name = name
        self.started = False

    def start(self) -> None:
        self.started = True


class _NoSpawnThreading:
    """顶替 service.threading：本模块只用到 Thread。"""

    Thread = _IdleThread


class BatchedScanCase(unittest.TestCase):
    """隔离临时工作区：主库、中转站库、批大小旋钮全在 tmp 下。"""

    def setUp(self) -> None:
        from app.core.config import settings
        from app.core.pending import service
        from app.core.pending import db
        from app.core.pending.dedupe import engine as dedupe
        from app.core.pending.dedupe import bankscan
        from app.core.pending.pool import service as pool
        from tests import bank_v2_support as bank

        self.settings = settings
        self.bank = bank
        self.service = service
        self.db = db
        self.dedupe = dedupe
        self.bankscan = bankscan
        self.pool = pool
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._cleanup_tmp)
        self._saved = (os.environ.get("JZO_DATA_DIR"), os.environ.get("JZO_PLUGINS_DIR"),
                       os.environ.get("JZO_DEDUPE_BATCH"),
                       os.environ.get("JZO_POOL_ADMIT_DISABLED"), settings.workspace_id)
        self.addCleanup(self._restore_env)
        os.environ["JZO_DATA_DIR"] = self.tmp.name
        os.environ["JZO_PLUGINS_DIR"] = str(PLUGIN_SOURCE_DIR)
        # 批大小旋钮：20 道题切成 4 批——小数据也能真看见「第 N/M 批」。
        os.environ["JZO_DEDUPE_BATCH"] = str(BATCH_SIZE)
        # 本模块判的是扫描本身；抽走会把命中的行搬出待审池，前提就对不上了。
        os.environ["JZO_POOL_ADMIT_DISABLED"] = "1"
        settings.workspace_id = None
        self.db_path = Path(self.tmp.name) / "banks" / f"{PLUGIN_ID}.v2.db"
        bank.init_bank(PLUGIN_ID, db_path=self.db_path)
        patcher = mock.patch.object(service, "threading", _NoSpawnThreading)
        patcher.start()
        self.addCleanup(patcher.stop)
        dedupe._scan_cache.clear()
        self.addCleanup(dedupe._scan_cache.clear)
        bankscan.reset_fingerprints()
        self.addCleanup(bankscan.reset_fingerprints)

    def _cleanup_tmp(self) -> None:
        import gc

        gc.collect()
        self.tmp.cleanup()

    def _restore_env(self) -> None:
        for key, value in zip(("JZO_DATA_DIR", "JZO_PLUGINS_DIR", "JZO_DEDUPE_BATCH",
                               "JZO_POOL_ADMIT_DISABLED"), self._saved[:4]):
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self.settings.workspace_id = self._saved[4]

    # ---------- 夹具 ----------

    def _seed_bank(self, count: int = BANK_SIZE) -> list[str]:
        """铺 count 道互不相同的选择题：题号零填充，保证按 id 升序 == 自然序。"""
        ids: list[str] = []
        for index in range(1, count + 1):
            question_id = "q_batched%04d" % index
            if index == 1:
                document = _doc(STEM_A)
            else:
                document = _doc("分批口径题第 %02d 号：求 $%d \\times %d$ 的值（　　）。"
                                % (index, index, index + 1))
            self.bank.create_question(PLUGIN_ID, {**document, "id": question_id})
            ids.append(question_id)
        return ids

    def _draft(self, *documents: dict) -> dict:
        return self.service.save_draft([{"question": document} for document in documents])

    def _scan_row(self, batch_id: str) -> dict:
        con = self.db.connect()
        try:
            row = con.execute("SELECT * FROM dedupe_scans WHERE batch_id = ?",
                              (batch_id,)).fetchone()
        finally:
            con.close()
        self.assertIsNotNone(row, "库里没有这一批的扫描行")
        return {key: row[key] for key in row.keys()}

    def _insert_pool_row(self, index: int) -> str:
        """直接铺一条重题池行：分页只读列表，不需要真抽走一遍。"""
        pool_id = "pool_" + ("%012x" % index)
        con = self.db.connect()
        try:
            con.execute(
                "INSERT INTO duplicate_pool (pool_id, item_id, batch_id, source_name,"
                " provider_id, main_id, level, percent, similarity, signals_json,"
                " doc_json, assets_json, created_at, updated_at)"
                " VALUES (?, ?, 'B-pool', '卷.docx', ?, 'q_batched0001', 'certain', ?,"
                " 1.0, '[]', '{}', '[]', ?, ?)",
                (pool_id, "p_paged%04d" % index, PLUGIN_ID, 100 - index, STAMP, STAMP),
            )
            con.commit()
        finally:
            con.close()
        return pool_id


class BatchingTest(BatchedScanCase):
    def test_01_batches_progress_and_cursor_are_visible(self) -> None:
        """20 行 / 每批 5 行 = 4 批：日志按批推进，状态里带批次数与游标。"""
        self._seed_bank()
        batch_id = self._draft(_doc(STEM_A))["batch_id"]
        with self.assertLogs("uvicorn.error", level="INFO") as captured:
            self.dedupe.warm_batch_scan(batch_id, PLUGIN_ID)
        state = self.dedupe.scan_state(batch_id)
        self.assertEqual(state["status"], "done", msg=str(state))
        self.assertEqual(state["batch_size"], BATCH_SIZE)
        self.assertEqual(state["batches"], 4, "20 行 / 每批 5 行 必须是 4 批")
        self.assertEqual(state["main_scanned"], BANK_SIZE)
        self.assertEqual(state["scanned"], 1, "scanned 仍是池内实读行数")
        self.assertEqual(state["bank_redundant"], 1)
        self.assertEqual(state["cursor"], {"page": 4, "id": "q_batched0020"})
        logged = "\n".join(captured.output)
        for index in (1, 2, 3, 4):
            self.assertIn("第 %d/4 批" % index, logged, "日志里要看得见批次推进")
        self.assertIn("已完成 20/20 行", logged)
        # 检查点行确实按页写过：最后一行是 done，主库实读 20 行
        row = self._scan_row(batch_id)
        self.assertEqual(row["status"], "done")
        self.assertEqual((int(row["scanned"]), int(row["main_scanned"])), (1, BANK_SIZE))

    def test_02_interrupted_scan_resumes_from_cursor(self) -> None:
        """扫到第 2 批落完检查点就断：下一次从 page=2 接着扫，候选不丢。"""
        ids = self._seed_bank()
        batch_id = self._draft(_doc(STEM_A))["batch_id"]
        pool_rows = self.dedupe._pool_rows_for_scan(batch_id)
        writer = self.dedupe._progress_writer(batch_id, PLUGIN_ID, 1)
        calls = {"n": 0}

        def hooked(snapshot: dict) -> None:
            writer(snapshot)
            calls["n"] += 1
            if calls["n"] >= 2:
                raise RuntimeError("模拟进程被杀：第 2 批检查点落完就断")

        with self.assertRaises(RuntimeError):
            self.bankscan.scan_batch(pool_rows, PLUGIN_ID, on_progress=hooked)

        # 断在半路：库里留着 running 检查点，游标与已扫行数都在
        before = self._scan_row(batch_id)
        self.assertEqual(before["status"], "running")
        self.assertEqual(int(before["main_scanned"]), 10, "两批各 5 行")
        progress = self.dedupe._parse_progress(before["message"])
        self.assertEqual((progress["page"], progress["done"], progress["total"]), (2, 10, 20))
        self.assertIn("扫描中：已完成 10/20 行（第 2/4 批）", str(before["message"]))
        interrupted = self.dedupe.scan_state(batch_id)
        self.assertEqual(interrupted["status"], "interrupted", "进程内没人在扫这一批")
        self.assertEqual(interrupted["progress"]["page"], 2)

        # 「重启」：进程内缓存与世代号归零，再从正常入口扫一次 → 从游标续
        self.dedupe._scan_cache.clear()
        self.dedupe._scan_seq = 0
        with self.assertLogs("uvicorn.error", level="INFO") as captured:
            self.dedupe.warm_batch_scan(batch_id, PLUGIN_ID)
        self.assertIn("续扫", "\n".join(captured.output))
        after = self.dedupe.scan_state(batch_id)
        self.assertEqual(after["status"], "done", msg=str(after))
        self.assertEqual(after["main_scanned"], BANK_SIZE)
        self.assertEqual(after["resumed_from"],
                         {"page": 2, "id": "q_batched0010", "done": 10})
        # 第 1 批就命中的候选没有因为续扫丢掉
        self.assertEqual(after["bank_redundant"], 1)
        self.assertEqual([item["existing_id"] for item in after["candidates"]], [ids[0]])

    def test_03_incremental_recomputes_only_the_changed_question(self) -> None:
        """改 1 道题 → 下一轮只重算 1 道（其余 19 道走 stamp 缓存）。"""
        self._seed_bank()
        batch_id = self._draft(_doc(STEM_A))["batch_id"]
        self.dedupe.warm_batch_scan(batch_id, PLUGIN_ID)
        first = self.dedupe.scan_state(batch_id)
        self.assertEqual(first["status"], "done")
        self.assertEqual(first["text_keys_recomputed"], BANK_SIZE, "第一轮冷缓存：全量重算")
        self.assertEqual(first["text_keys_reused"], 0)

        self.bank.update_question(
            PLUGIN_ID, "q_batched0007",
            {"stem": "分批口径题第 07 号（改过）：求 $7 \\times 8$ 的值（　　）。"})
        self.dedupe._scan_cache.clear()
        self.dedupe.warm_batch_scan(batch_id, PLUGIN_ID)
        second = self.dedupe.scan_state(batch_id)
        self.assertEqual(second["status"], "done")
        self.assertEqual(second["text_keys_recomputed"], 1, "只有改过的那一道要重算")
        self.assertEqual(second["text_keys_reused"], BANK_SIZE - 1)
        self.assertEqual(second["main_scanned"], BANK_SIZE)


class PoolPagingTest(BatchedScanCase):
    def test_04_list_pool_pages_by_limit_offset_and_reports_total(self) -> None:
        """limit=5&offset=10：第 11~15 条 + total=25（过滤后的总数，不是这一页）。"""
        for index in range(1, 26):
            self._insert_pool_row(index)
        every = self.pool.list_pool()["items"]
        self.assertEqual(len(every), 25, "不传 limit 仍是老口径：整份")
        page = self.pool.list_pool(limit=5, offset=10)
        self.assertEqual(page["total"], 25)
        self.assertEqual(page["limit"], 5)
        self.assertEqual(page["offset"], 10)
        self.assertEqual([item["pool_id"] for item in page["items"]],
                         [item["pool_id"] for item in every[10:15]])
        tail = self.pool.list_pool(limit=5, offset=23)
        self.assertEqual([item["pool_id"] for item in tail["items"]],
                         [item["pool_id"] for item in every[23:25]])
        self.assertEqual(tail["total"], 25, "超尾一页也给 total")
        # 越界参数只影响给出多少，绝不被拖成一次全量：limit 夹到 200、负数当 0
        self.assertEqual(self.pool.list_pool(limit=999)["limit"], 200)
        self.assertEqual(self.pool.list_pool(limit=5, offset=-3)["offset"], 0)
        # 档位过滤先于分页：总数是过滤后的总数
        self.assertEqual(self.pool.list_pool(tier="loose", limit=5, offset=0)["total"], 25)

    def test_05_http_route_forwards_paging_and_rejects_negative(self) -> None:
        """接口层同一口径：limit/offset 透传到 service；负数回 400。"""
        from fastapi import HTTPException

        from app.api import pending as pending_api

        for index in range(1, 26):
            self._insert_pool_row(index)
        body = pending_api.pending_pool_list(tier="loose", limit=5, offset=10)
        self.assertEqual(body["total"], 25)
        self.assertEqual(len(body["items"]), 5)
        for bad in ((-1, 0), (0, -1)):
            with self.assertRaises(HTTPException) as caught:
                pending_api.pending_pool_list(tier="", limit=bad[0], offset=bad[1])
            self.assertEqual(caught.exception.status_code, 400)
            self.assertEqual(caught.exception.detail["code"], "pool_page_invalid")


if __name__ == "__main__":
    unittest.main()
