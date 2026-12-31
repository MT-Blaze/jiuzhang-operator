# -*- coding: utf-8 -*-
"""题库查重快照缓存：重复调用走内存快照，库变化后结果及时更新。

覆盖：
1. ``duplicate_groups`` 第二次起不再全库 ``assemble``（走按库指纹缓存的文档快照）；
2. ``bank_rows_snapshot`` 与 ``duplicate_groups`` 共用同一份文档快照；
3. 未筛选的 ``list_questions`` 分页在快照已热时直接切片（与录题一键剔除共用）；
4. 新增 / 删除题目后库指纹变化，缓存失效并返回最新分组（不返回陈旧结果）。

运行：``.venv/Scripts/python.exe -m unittest tests.test_dedupe_snapshot_cache``
"""

from __future__ import annotations

import importlib
import os
import sys
import tempfile
import time
import unittest
import uuid
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tests import editor_v2_support, bank_v2_support  # noqa: E402
from app.core.config import plugin_source_root, settings  # noqa: E402
from app.core.pending import service as pending  # noqa: E402
from app.core.pending.dedupe import engine as dedupe_engine  # noqa: E402
from app.core.pending.dedupe import bankscan  # noqa: E402

PLUGIN_SOURCE_DIR = plugin_source_root() or (ROOT.parent / "jiuzhang-plugins" / "src")
PLUGIN_ID = bank_v2_support.PLUGIN_ID


def _doc(question_id: str, stem: str, answer: str = "A") -> dict:
    return {
        "id": question_id,
        "schema_version": "1.0",
        "stem_key": "s_" + uuid.uuid4().hex,
        "prompt": "",
        "type": "single_choice",
        "stem": stem,
        "difficulty": "L2",
        "options": [
            {"key": "A", "content": "$1$"},
            {"key": "B", "content": "$2$"},
            {"key": "C", "content": "$3$"},
            {"key": "D", "content": "$4$"},
        ],
        "answer": {"kind": "choice", "choice_keys": [answer], "final": answer},
        "solution": "由题意直接代入即得。",
        "extensions": {"org.jiuzhang.core-bank.grade": {"grade": "高一"}},
        "meta": {"status": "published"},
    }


class SnapshotCacheCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self._saved = (os.environ.get("JZO_DATA_DIR"), os.environ.get("JZO_PLUGINS_DIR"),
                       settings.workspace_id)
        self.addCleanup(self._restore_env)
        os.environ["JZO_DATA_DIR"] = self.tmp.name
        os.environ["JZO_PLUGINS_DIR"] = str(PLUGIN_SOURCE_DIR)
        settings.workspace_id = None
        self.addCleanup(bank_v2_support.uninstall)
        self.service = bank_v2_support.init_bank()
        package = self.service.__class__.__module__
        self.compat_doc = importlib.import_module(package + ".bank_engine.compat_doc")
        self.compat_cache = importlib.import_module(package + ".bank_engine.compat_cache")
        self.compat_cache.invalidate()

    def _restore_env(self) -> None:
        data_dir, plugins, workspace = self._saved
        for key, value in (("JZO_DATA_DIR", data_dir), ("JZO_PLUGINS_DIR", plugins)):
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        settings.workspace_id = workspace

    def _create(self, question_id: str, stem: str):
        return bank_v2_support.create_question(PLUGIN_ID, _doc(question_id, stem))

    def test_01_duplicate_groups_second_call_is_cached_and_shared(self) -> None:
        self._create("q_dup00001", "已知 $x^2-1=0$，则 $x$ 的值为（　　）。")
        self._create("q_dup00002", "已知 $x^2-1=0$，则 $x$ 的值为（　　）。")
        self._create("q_solo0001", "计算 $3+4$ 的值（　　）。")
        original = self.compat_doc.assemble
        calls = {"n": 0}

        def counted(*args, **kwargs):
            calls["n"] += 1
            return original(*args, **kwargs)

        with mock.patch.object(self.compat_doc, "assemble", side_effect=counted):
            first_started = time.perf_counter()
            first = self.service.duplicate_groups()
            first_ms = (time.perf_counter() - first_started) * 1000
            self.assertEqual(first["scanned"], 3)
            self.assertEqual(first["group_count"], 1)
            self.assertEqual(calls["n"], 1, "首次需要全库装配一次")

            second_started = time.perf_counter()
            second = self.service.duplicate_groups()
            second_ms = (time.perf_counter() - second_started) * 1000
            self.assertEqual(calls["n"], 1, "第二次命中快照/结果缓存，不再全库装配")
            self.assertEqual(second, first)

            rows = self.service.bank_rows_snapshot()
            self.assertEqual(len(rows), 3)
            self.assertEqual(calls["n"], 1, "bank_rows_snapshot 共用同一份文档快照")
            self.assertEqual(self.service.bank_rows_snapshot()[0]["id"], rows[0]["id"])
            self.assertEqual(calls["n"], 1)

            items, total = self.service.list_questions(page=1, page_size=2)
            self.assertEqual(calls["n"], 1, "分页在快照热时直接切片，不再逐页装配")
            self.assertEqual(total, 3)
            self.assertEqual(len(items), 2)
            print("\n[快照缓存实测] 首次 duplicate_groups=%.1fms 第二次=%.1fms"
                  % (first_ms, second_ms))

    def test_02_writes_invalidate_snapshot_and_duplicate_groups(self) -> None:
        self._create("q_dup00001", "已知 $x^2-1=0$，则 $x$ 的值为（　　）。")
        self._create("q_dup00002", "已知 $x^2-1=0$，则 $x$ 的值为（　　）。")
        before = self.service.duplicate_groups()
        self.assertEqual(before["group_count"], 1)
        # 新增一道题：库文件/WAL 指纹变化，快照必须失效。
        created = self._create("q_new00001", "求 $\\sqrt{9}$ 的值（　　）。")
        after = self.service.duplicate_groups()
        self.assertEqual(after["scanned"], 3, "新增题目后重复组结果必须更新")
        self.assertEqual(after["group_count"], 1)
        rows = self.service.bank_rows_snapshot()
        self.assertIn(str(created["id"]), [row["id"] for row in rows],
                      "新增题目后快照必须包含新题")

        # 删除一道副本：分组必须随库变化而更新（不能返回陈旧重复组）。
        bank_v2_support.delete_question(PLUGIN_ID, str(created["id"]))
        dups = [row["id"] for row in self.service.bank_rows_snapshot()
                if row["stem"].startswith("已知")]
        self.assertEqual(len(dups), 2)
        bank_v2_support.delete_question(PLUGIN_ID, dups[1])
        final = self.service.duplicate_groups()
        self.assertEqual(final["scanned"], 1,
                         "删除副本后重复组必须重算，不能返回陈旧结果")
        self.assertEqual(final["group_count"], 0)


class BatchScanPageCacheCase(unittest.TestCase):
    """录题一键剔除的分页读：第二次命中进程内页缓存；题库写入后失效重读。"""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        self._saved = (os.environ.get("JZO_DATA_DIR"), os.environ.get("JZO_PLUGINS_DIR"),
                       settings.workspace_id)
        self.addCleanup(self._restore_env)
        os.environ["JZO_DATA_DIR"] = self.tmp.name
        os.environ["JZO_PLUGINS_DIR"] = str(PLUGIN_SOURCE_DIR)
        settings.workspace_id = None
        self.addCleanup(bank_v2_support.uninstall)
        self.service = bank_v2_support.init_bank()
        package = self.service.__class__.__module__
        self.compat_cache = importlib.import_module(package + ".bank_engine.compat_cache")
        self.compat_cache.invalidate()
        bankscan.reset_page_cache()

    def _restore_env(self) -> None:
        data_dir, plugins, workspace = self._saved
        for key, value in (("JZO_DATA_DIR", data_dir), ("JZO_PLUGINS_DIR", plugins)):
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        settings.workspace_id = workspace

    def test_01_second_dryrun_uses_page_cache_and_bank_writes_invalidate(self) -> None:
        stem = "分页缓存题：求 $x^2-4=0$ 的正根。"
        created = bank_v2_support.create_question(PLUGIN_ID, _doc("q_page0001", stem))
        batch = pending.save_draft([
            {"question": _doc("p_one", stem)},
            {"question": _doc("p_two", "分页缓存独有题：计算 $2+3$。")},
        ])
        batch_id = str(batch["batch_id"])
        calls = {"n": 0}
        original = bankscan._page_row

        def counted(document):
            calls["n"] += 1
            return original(document)

        with mock.patch.object(bankscan, "_page_row", side_effect=counted):
            first = dedupe_engine.batch_duplicate_groups(batch_id, PLUGIN_ID)
            self.assertEqual(first["main_scanned"], 1)
            self.assertEqual([group["reason"] for group in first["groups"]], ["bank"])
            first_calls = calls["n"]
            self.assertEqual(first_calls, 1)
            second = dedupe_engine.batch_duplicate_groups(batch_id, PLUGIN_ID)
            self.assertEqual(calls["n"], first_calls, "第二次命中页缓存，不重建行")
            self.assertEqual(second["groups"], first["groups"])
            # 题库写入（删除）→ 库文件指纹变化 → 页缓存失效并重读最新结果。
            bank_v2_support.delete_question(PLUGIN_ID, str(created["id"]))
            third = dedupe_engine.batch_duplicate_groups(batch_id, PLUGIN_ID)
            self.assertEqual(third["main_scanned"], 0)
            self.assertEqual(third["groups"], [])
            # 再新增一道同题面原题：主库行数回到 1、分组跟上，且分页缓存已重读。
            fresh = bank_v2_support.create_question(
                PLUGIN_ID, _doc("q_page0002", stem))
            fourth = dedupe_engine.batch_duplicate_groups(batch_id, PLUGIN_ID)
            self.assertEqual(fourth["main_scanned"], 1)
            self.assertEqual(fourth["groups"][0]["existing_id"], str(fresh["id"]))
            self.assertGreater(calls["n"], first_calls, "题库变化后页缓存必须失效重读")


if __name__ == "__main__":
    unittest.main()
