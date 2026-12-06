"""预填字典快照的 single-flight 与降级补写回归。

钉四条（2026-12-06 事故）：
- 并发冷启只允许建一份字典快照，其余请求等它，不许各自冷启各自超时；
- 引擎回的空载荷不算「字典到了」，不许缓存 60 秒把整批预填废掉；
- 超预算降级后，快照一就绪必须把这一批重跑一遍，meta 落回 degraded=false 且字段齐全；
- 老师先手填了别的字段，也不许把 degraded 标记抹掉（否则空着的字段永远补不上）。

运行：.venv\\Scripts\\python.exe -m unittest tests.test_pending_meta_singleflight
"""

from __future__ import annotations

import json
import os
import sqlite3
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.core.config import settings  # noqa: E402
from tests import bank_v2_support  # noqa: E402
from tests import editor_v2_support  # noqa: F401,E402
from app.core.pending import service  # noqa: E402
from app.core.pending.meta import autofill_store, manual  # noqa: E402
from app.core.pending import db as pending_db  # noqa: E402

FAKE_DICT = {
    "grades": [{"id": 10, "name": "高一"}],
    "subjects": [{"id": 2, "name": "数学"}],
    "regions": [{"id": 71, "name": "大庆", "level": 2}],
    "exam_types": [],
    "exam_levels": [],
    "schools": [],
}
EMPTY_DICT = {"grades": [], "subjects": [], "regions": [],
              "exam_types": [], "exam_levels": [], "schools": []}


class _Case(unittest.TestCase):
    """临时工作区 + 真插件引擎；每个用例自己的字典快照从冷态开始。"""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self._saved = (settings.workspace_id, os.environ.get("JZO_DATA_DIR"),
                       os.environ.get("JZO_PLUGINS_DIR"))
        os.environ["JZO_DATA_DIR"] = self.tmp.name
        os.environ["JZO_PLUGINS_DIR"] = str(bank_v2_support.plugin_source_dir())
        settings.workspace_id = None
        self.addCleanup(self._restore)
        bank_v2_support.install()
        self.addCleanup(bank_v2_support.uninstall)
        autofill_store.invalidate_dict_snapshot()

    def _restore(self) -> None:
        workspace_id, data_dir, plugins = self._saved
        settings.workspace_id = workspace_id
        for key, value in (("JZO_DATA_DIR", data_dir), ("JZO_PLUGINS_DIR", plugins)):
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    def _patch_fetch(self, fn) -> None:
        real = autofill_store._fetch_dicts
        autofill_store._fetch_dicts = fn

        def restore() -> None:
            autofill_store._fetch_dicts = real
            autofill_store.invalidate_dict_snapshot()

        self.addCleanup(restore)

    def _meta(self, batch_id: str) -> dict:
        con = sqlite3.connect(str(pending_db.pending_db_path()))
        try:
            row = con.execute("SELECT meta_json FROM batches WHERE batch_id = ?",
                              (batch_id,)).fetchone()
        finally:
            con.close()
        return json.loads(row[0] or "{}")


class SingleFlightTest(_Case):
    def test_01_concurrent_cold_calls_share_one_build(self) -> None:
        calls: list[float] = []

        def slow() -> dict:
            calls.append(time.monotonic())
            time.sleep(0.12)
            return dict(FAKE_DICT)

        self._patch_fetch(slow)
        autofill_store.invalidate_dict_snapshot()
        with ThreadPoolExecutor(max_workers=5) as pool:
            outcomes = list(pool.map(
                lambda _index: autofill_store.dict_snapshot(), range(5)))
        self.assertEqual(len(calls), 1, "5 个并发冷启只许建一次快照")
        self.assertTrue(any(data is None for data, _spent in outcomes),
                        "100ms 预算内的请求等不到 120ms 的构建，必须先降级返回")
        deadline = time.monotonic() + 3.0
        while autofill_store._DICT_DATA is None and time.monotonic() < deadline:
            time.sleep(0.02)
        data, _spent = autofill_store.dict_snapshot()
        self.assertIsNotNone(data, "构建线程跑完后，下一次调用必须命中缓存")
        self.assertEqual(data["regions"][0]["name"], "大庆")
        self.assertEqual(len(calls), 1, "跑完后再取也不许重新冷启")

    def test_02_an_empty_payload_is_not_cached_as_success(self) -> None:
        calls: list[int] = []

        def flip() -> dict:
            calls.append(1)
            return EMPTY_DICT if len(calls) == 1 else dict(FAKE_DICT)

        self._patch_fetch(flip)
        autofill_store.invalidate_dict_snapshot()
        original = autofill_store.DICT_RETRY_SECONDS
        autofill_store.DICT_RETRY_SECONDS = 0.0
        self.addCleanup(setattr, autofill_store, "DICT_RETRY_SECONDS", original)
        first, _spent = autofill_store.dict_snapshot()
        self.assertIsNone(first, "六类字典全空 = 字典没到，不能当成功")
        self.assertIsNone(autofill_store._DICT_DATA)
        second, _spent = autofill_store.dict_snapshot()
        self.assertIsNotNone(second, "空载荷之后必须还能再取到真字典")
        self.assertEqual(len(calls), 2, "空载荷没进缓存，第二次要真的再取一遍")

    def test_03_readback_accepts_a_stale_snapshot(self) -> None:
        def slow() -> dict:
            time.sleep(0.12)
            return dict(FAKE_DICT)

        self._patch_fetch(slow)
        autofill_store.invalidate_dict_snapshot()
        with autofill_store._DICT_LOCK:
            autofill_store._DICT_DATA = dict(FAKE_DICT)
            autofill_store._DICT_AT = time.monotonic() - autofill_store.DICT_TTL_SECONDS - 1.0
        fresh, _spent = autofill_store.dict_snapshot()
        self.assertIsNone(fresh, "预填路径只认新鲜字典，过期就不能当成功")
        stale, _spent = autofill_store.dict_snapshot(allow_stale=True)
        self.assertIsNotNone(stale, "读回路径要能拿过期快照反查名字，不能显示空白")
        self.assertEqual(stale["regions"][0]["name"], "大庆")


class DeferredBackfillTest(_Case):
    def test_01_a_slow_dictionary_is_backfilled_after_the_budget(self) -> None:
        real = autofill_store._fetch_dicts

        def slow() -> object:
            time.sleep(0.12)
            return real()

        self._patch_fetch(slow)
        autofill_store.invalidate_dict_snapshot()
        name = "大庆铁人中学2024-2025学年高一下学期期中考试数学.pdf"
        result = service.create_batch(source_name=name)
        batch_id = result["batch_id"]
        immediate = self._meta(batch_id)
        self.assertTrue(immediate["autofill"]["degraded"], "超预算这一轮先降级")
        self.assertIsNone(immediate.get("region_id"))
        self.assertIsNone(immediate.get("exam_level_id"))

        deadline = time.monotonic() + 5.0
        meta = immediate
        while time.monotonic() < deadline:
            meta = self._meta(batch_id)
            if not meta["autofill"]["degraded"]:
                break
            time.sleep(0.05)
        self.assertFalse(meta["autofill"]["degraded"], "快照就绪后必须把这一批重跑一遍")
        self.assertEqual(meta["region_id"], 71)
        self.assertEqual(meta["school_ids"], ["sch_7c93522a999"])
        self.assertEqual(meta["exam_level_id"], 7)
        self.assertEqual(meta["grade_id"], 10)
        self.assertNotIn("region", meta, "名称字符串不进库，只存主键")

        card = next(item for item in service.batch_list()["batches"]
                    if item["batch_id"] == batch_id)
        self.assertEqual(card["meta"]["region"], "大庆", "读回按字典反查名字")
        self.assertEqual(card["meta"]["exam_level"], "学校统考")
        self.assertEqual(card["meta"]["school_details"][0]["full_name"], "大庆铁人中学")

    def test_02_a_manual_save_does_not_cancel_the_backfill(self) -> None:
        real = autofill_store._fetch_dicts

        def slow() -> object:
            # 1 秒：确保老师这次 patch 落在补写之前，测的才是「patch 不取消补写」。
            time.sleep(1.0)
            return real()

        self._patch_fetch(slow)
        autofill_store.invalidate_dict_snapshot()
        result = service.create_batch(
            source_name="大庆铁人中学2024-2025学年高一下学期期中考试数学.pdf")
        batch_id = result["batch_id"]
        self.assertTrue(self._meta(batch_id)["autofill"]["degraded"])
        # 老师先改年份（面板 patch 会让 mark_manual 重写 autofill 块）：
        # 降级标记必须留着，后台补写还要把地区 / 学校 / 层级补进来。
        service.set_batch_meta(batch_id, {"year": 2023})
        self.assertTrue(self._meta(batch_id)["autofill"]["degraded"])

        deadline = time.monotonic() + 5.0
        meta = self._meta(batch_id)
        while time.monotonic() < deadline:
            meta = self._meta(batch_id)
            if not meta["autofill"]["degraded"]:
                break
            time.sleep(0.05)
        self.assertFalse(meta["autofill"]["degraded"])
        self.assertEqual(meta["year"], 2023, "老师手填的年份一个字都不许被覆盖")
        self.assertEqual(meta["region_id"], 71)
        self.assertEqual(meta["school_ids"], ["sch_7c93522a999"])
        self.assertEqual(meta["exam_level_id"], 7)
        self.assertEqual(meta["autofill"]["fields"]["year"]["source"], "manual")

    def test_03_a_manual_edit_keeps_the_degraded_marker(self) -> None:
        previous = {"year": None,
                    "autofill": {"degraded": True, "fields": {},
                                 "source_name": "x.pdf"}}
        after = manual.mark_manual(previous, {"year": 2023, "autofill": {}})
        self.assertTrue(after["autofill"]["degraded"],
                        "手填年份不许把「还没补完」的标记抹掉")
        self.assertEqual(after["autofill"]["fields"]["year"]["source"], "manual")


if __name__ == "__main__":
    unittest.main()
