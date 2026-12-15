# -*- coding: utf-8 -*-
"""试卷级内容查重（2026-12-15）：同卷不同格式（扫描版 vs 文本层 PDF）的识别。

判定口径：题目落池后按内容指纹与主库 / 更早批次比对，可用题 ≥2、命中 ≥2 且
%≥ 80% 判为同一套试卷；默认拦下存入主库，老师点【仍要录入】显式解除拦截。

运行：``.venv/Scripts/python.exe -m unittest tests.test_pending_exam_dup``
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
from app.core.pending import db  # noqa: E402
from app.core.pending import service  # noqa: E402
from app.core.pending.dedupe import exam_dup  # noqa: E402

PLUGIN_SOURCE_DIR = plugin_source_root() or (ROOT / "plugins")
PLUGIN_ID = "org.jiuzhang.bank-engine"

STEM_1 = "已知 $x^2-5x+6=0$，求它的两个根之和（　　）。"
STEM_1_SCAN = "已知 \\(x^2 - 5x + 6 = 0\\)，求它的两个根之和（ ）。"
STEM_2 = "一个袋子里有 3 个红球和 2 个白球，任取一球是红球的概率是（　　）。"
STEM_3 = "计算 $\\dfrac{1}{2}+\\dfrac{1}{3}$ 的值（　　）。"
STEM_4 = "若 $a>b>0$，则下列不等式一定成立的是（　　）。"
STEM_5 = "函数 $f(x)=x^2-2x$ 的最小值是多少（　　）。"


def _doc(stem: str, options: list[str] | None = None) -> dict:
    labels = "ABCD"
    bodies = options or ["$2$", "$5$", "$6$", "$11$"]
    return {
        "type": "single_choice",
        "stem_key": "s_" + uuid.uuid4().hex,
        "prompt": "",
        "stem": stem,
        "difficulty": "L2",
        "options": [{"key": labels[i], "content": body} for i, body in enumerate(bodies)],
        "answer": {"kind": "choice", "choice_keys": ["A"], "final": "A"},
    }


class ExamDupCase(unittest.TestCase):
    def setUp(self) -> None:
        from app.core.config import settings

        self.settings = settings
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self._saved = (os.environ.get("JZO_DATA_DIR"),
                       os.environ.get("JZO_PLUGINS_DIR"),
                       settings.workspace_id)
        self.addCleanup(self._restore_env)
        os.environ["JZO_DATA_DIR"] = self.tmp.name
        os.environ["JZO_PLUGINS_DIR"] = str(PLUGIN_SOURCE_DIR)
        settings.workspace_id = None

    def _restore_env(self) -> None:
        data_dir, plugins, workspace = self._saved
        for key, value in (("JZO_DATA_DIR", data_dir), ("JZO_PLUGINS_DIR", plugins)):
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self.settings.workspace_id = workspace

    def _new_batch(self, name: str, docs: list[dict]) -> tuple[str, list[str]]:
        sha = hashlib.sha256(("bytes:" + uuid.uuid4().hex).encode("utf-8")).hexdigest()
        created = service.create_batch(source_name=name, source_sha256=sha)
        batch_id = str(created["batch_id"])
        saved = service.save_draft([{"question": doc} for doc in docs], batch_id=batch_id)
        return batch_id, list(saved.get("saved_ids") or [])

    def _check(self, batch_id: str, bank_rows: list[dict] | None = None) -> dict | None:
        with mock.patch.object(exam_dup.backend_client, "call",
                               return_value=bank_rows or []):
            return exam_dup.check_batch_exam_duplicate(batch_id)

    def test_01_same_exam_different_format_flagged_from_prior_batch(self) -> None:
        first, _ = self._new_batch("卷子A-文本版.pdf", [_doc(STEM_1), _doc(STEM_2)])
        second, second_ids = self._new_batch("卷子A-扫描版.pdf", [
            _doc(STEM_1_SCAN), _doc(STEM_2)])
        self.assertFalse((self._check(first) or {}).get("duplicate"))
        info = self._check(second)
        self.assertTrue(info["duplicate"])
        self.assertEqual(info["prior_batch_id"], first)
        self.assertEqual((info["matched"], info["total"]), (2, 2))
        self.assertFalse(info["forced"])
        # 批次卡片把结论带出去，供前端画「已录过」徽标与【仍要录入】。
        card = service.batch_list()["batches"]
        target = next(item for item in card if item["batch_id"] == second)
        self.assertEqual(target["exam_duplicate"]["prior_batch_id"], first)
        # 默认拦下存入主库。
        with self.assertRaises(service.PendingError) as caught:
            exam_dup.guard_approve({"batch_id": second, "id": second_ids[0]})
        self.assertIn("已经录过", str(caught.exception))
        # 老师明确点【仍要录入】后解除拦截。
        result = exam_dup.force_batch(second)
        self.assertTrue(result["forced"])
        exam_dup.guard_approve({"batch_id": second, "id": second_ids[0]})

    def test_02_same_exam_matches_main_bank_rows(self) -> None:
        batch, _ = self._new_batch("主库已有卷-扫描版.pdf", [_doc(STEM_3), _doc(STEM_4)])
        bank_rows = [
            {"id": "q_bank00001", "type": "single_choice",
             "stem": "计算 $\\frac{1}{2} + \\frac{1}{3}$ 的值（ ）。",
             "options": [{"key": "A", "content": "$2$"}, {"key": "B", "content": "$5$"},
                         {"key": "C", "content": "$6$"}, {"key": "D", "content": "$11$"}]},
            {"id": "q_bank00002", "type": "single_choice",
             "stem": "若 $a > b > 0$，则下列不等式一定成立的是（ ）。",
             "options": [{"key": "A", "content": "$2$"}, {"key": "B", "content": "$5$"},
                         {"key": "C", "content": "$6$"}, {"key": "D", "content": "$11$"}]},
        ]
        info = self._check(batch, bank_rows)
        self.assertTrue(info["duplicate"])
        self.assertEqual(info["source"], "main")
        self.assertEqual(info["main_matched"], 2)
        self.assertEqual(info["prior_batch_id"], "")
        with self.assertRaises(service.PendingError):
            exam_dup.guard_approve({"batch_id": batch})

    def test_03_threshold_requires_eighty_percent(self) -> None:
        batch, _ = self._new_batch("大半不同的卷.pdf", [
            _doc(STEM_1), _doc(STEM_2), _doc(STEM_3), _doc(STEM_4), _doc(STEM_5)])
        bank_rows = [
            {"id": "q_bank00001", "type": "single_choice", "stem": STEM_1,
             "options": _doc(STEM_1)["options"]},
            {"id": "q_bank00002", "type": "single_choice", "stem": STEM_2,
             "options": _doc(STEM_2)["options"]},
        ]
        info = self._check(batch, bank_rows)
        self.assertFalse(info["duplicate"])
        self.assertEqual(info["main_matched"], 2)
        # 未过门槛不拦存入。
        exam_dup.guard_approve({"batch_id": batch})

    def test_04_manual_draft_batches_are_not_exam_checked(self) -> None:
        saved = service.save_draft([{"question": _doc(STEM_1)}, {"question": _doc(STEM_2)}])
        batch_id = str(saved["batch_id"])
        self.assertIsNone(exam_dup.check_batch_exam_duplicate(batch_id))


if __name__ == "__main__":
    unittest.main()
