"""「一键剔除」dry-run 改分批读：``batch_duplicate_groups`` 不再整份快照进内存。

钉两条（任务卡「一键剔除预演改分批」）：

- 主库按 ``bankscan.bank_row_page``（能力层 ``list_questions(page, page_size)``）逐页读：
  20 道池内题 + 5 道主库题、页大小 2 时，分页口子必须被调多次而不是一次；
- 结论与改造前（``group_duplicates(rows, bank_rows_snapshot())`` 一次算完）逐键一致：
  ``groups`` / ``drop_ids`` / ``drop_fingerprints`` / ``redundant`` / ``scanned`` /
  ``main_scanned``。

运行：``.venv/Scripts/python.exe -m unittest tests.test_pending_dedupe_dryrun_paging``
"""

from __future__ import annotations

from tests import editor_v2_support  # noqa: F401  把插件后端挂回 app.core.pending

import json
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

from app.core.config import settings  # noqa: E402
from app.core.pending import service  # noqa: E402
from app.core.pending.dedupe import engine as dedupe  # noqa: E402
from tests import bank_v2_support  # noqa: E402

PLUGIN_ID = bank_v2_support.PLUGIN_ID
BATCH_SIZE = "2"


def _doc(stem: str) -> dict:
    """一道合契约 3.0 的单选题；只换题干就能造出「指纹相同 / 不同」两种料。"""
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
        "solution": "由题意直接代入即得。",
    }


STEM_A = "分批预演题甲：求 $f(x)=x^2-1$ 的零点个数（　　）。"
STEM_B = "分批预演题乙：已知 $AB=3$、$AC=4$，求角 $A$ 的大小（　　）。"
STEM_C = "分批预演题丙：求 $\\lim_{x\\to 0}\\sin x / x$（　　）。"


class DryRunPagingTest(unittest.TestCase):
    """临时工作区：池库与主库都落在同一座 tmp 下，页大小压到 2 逼出多页。"""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self._saved = tuple(os.environ.get(key) for key in (
            "JZO_DATA_DIR", "JZO_PLUGINS_DIR", "JZO_POOL_ADMIT_DISABLED", "JZO_DEDUPE_BATCH",
        ))
        self._saved_workspace = settings.workspace_id
        self.addCleanup(self._restore_env)
        os.environ["JZO_DATA_DIR"] = self.tmp.name
        os.environ["JZO_PLUGINS_DIR"] = str(bank_v2_support.plugin_source_dir())
        # 自动抽走会把命中的行从待审池搬走，dry-run 的「池内 20 行」前提就没了。
        os.environ["JZO_POOL_ADMIT_DISABLED"] = "1"
        os.environ["JZO_DEDUPE_BATCH"] = BATCH_SIZE
        settings.workspace_id = None
        self.service = service
        bank_v2_support.install()
        self.addCleanup(bank_v2_support.uninstall)
        dedupe._scan_cache.clear()
        self.addCleanup(dedupe._scan_cache.clear)

    def _restore_env(self) -> None:
        settings.workspace_id = self._saved_workspace
        for key, value in zip(("JZO_DATA_DIR", "JZO_PLUGINS_DIR",
                               "JZO_POOL_ADMIT_DISABLED", "JZO_DEDUPE_BATCH"), self._saved):
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    def _seed_bank(self, *docs: dict) -> None:
        for index, document in enumerate(docs, start=1):
            bank_v2_support.create_question(
                PLUGIN_ID, {**document, "id": f"q_dryrun{index:04d}"})

    def _wait_scan(self, batch_id: str, timeout: float = 30.0) -> None:
        """等后台初查收口：它自己也会分页读主库，收口之后数页才干净。"""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if dedupe.scan_state(batch_id).get("status") == "done":
                return
            time.sleep(0.02)
        self.fail(f"后台初查未在 {timeout} 秒内收口")

    def _old_plan(self, batch_id: str) -> tuple[dict, int]:
        """改造前的口径：整份主库快照 + 一次 group_duplicates 算完。"""
        snapshot = dedupe.bank_rows_snapshot(PLUGIN_ID)
        con = self.service.connect()
        try:
            rows = con.execute(
                "SELECT id, doc_json, assets_json, seq FROM pending_questions"
                " WHERE batch_id = ? ORDER BY seq ASC, id ASC",
                (batch_id,),
            ).fetchall()
        finally:
            con.close()
        return dedupe.group_duplicates(rows, snapshot), len(snapshot)

    def test_01_twenty_questions_are_grouped_page_by_page(self) -> None:
        self._seed_bank(_doc(STEM_A), _doc(STEM_B), _doc(STEM_C),
                        _doc("分批预演题丁：求 $\\sqrt{2}$ 的近似值（　　）。"),
                        _doc("分批预演题戊：求 $1+2+3+4$ 的和（　　）。"))
        pool = ([_doc(STEM_A), _doc(STEM_A), _doc(STEM_A),
                 _doc(STEM_B), _doc(STEM_B), _doc(STEM_C)]
                + [_doc(f"分批预演独有题 {index:02d}：求 ${index}+{index}$ 的值（　　）。")
                   for index in range(1, 15)])
        saved = self.service.save_draft([{"question": document} for document in pool])
        batch_id = saved["batch_id"]
        # 2026-12-15 起录题阶段已取消后台初查线程，这里没有初查要等，直接验 dry-run 分页。

        calls: list[tuple[str, int]] = []
        real_page = dedupe.bankscan.bank_row_page

        def counting_page(provider_id: str, page: int = 1, batch_size=None):
            calls.append((provider_id, int(page)))
            return real_page(provider_id, page, batch_size)

        with mock.patch.object(dedupe.bankscan, "bank_row_page", side_effect=counting_page), \
                mock.patch.object(dedupe, "bank_rows_snapshot",
                                  side_effect=AssertionError("dry-run 不许再读整份快照")):
            plan = dedupe.batch_duplicate_groups(batch_id, PLUGIN_ID)

        old, old_main_scanned = self._old_plan(batch_id)
        print("\n[分页调用]", json.dumps(calls, ensure_ascii=False))
        print("[新 plan]", json.dumps({key: plan[key] for key in (
            "scanned", "redundant", "drop_ids", "live_after", "will_empty", "main_scanned")},
            ensure_ascii=False))
        print("[旧 plan]", json.dumps({key: old[key] for key in (
            "scanned", "redundant", "drop_ids")}, ensure_ascii=False),
            "main_scanned=", old_main_scanned)

        self.assertEqual(20, plan["scanned"], "20 道池内题全进清单")
        self.assertGreaterEqual(len(calls), 2, "分页读必须翻多页，不许退化成一次整份读")
        self.assertEqual(sorted(page for _, page in calls),
                         list(range(1, len(calls) + 1)), "页号必须从 1 起连续")
        self.assertEqual(plan["main_scanned"], old_main_scanned, "主库行数同一把尺子")
        self.assertEqual(plan["groups"], old["groups"], "分组逐条一致")
        self.assertEqual(plan["drop_ids"], old["drop_ids"], "默认勾选集一致")
        self.assertEqual(plan["drop_fingerprints"], old["drop_fingerprints"], "匹配指纹一致")
        self.assertEqual(plan["redundant"], old["redundant"])
        self.assertEqual(plan["scanned"], old["scanned"])
        self.assertEqual(plan["live_after"], old["scanned"] - len(old["drop_ids"]))
        self.assertEqual(4, plan["redundant"], "批内 3 条 + 主库 1 条")
        self.assertEqual(["batch", "batch", "bank"],
                         [group["reason"] for group in plan["groups"]])
        # live_after 按默认勾选集（drop_ids 只含批内组）算，主库那一条不在默认勾选里。
        self.assertEqual(17, plan["live_after"])


if __name__ == "__main__":
    unittest.main()
