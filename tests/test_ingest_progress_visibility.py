# -*- coding: utf-8 -*-
"""进度可见性（2026-12-07 卡）：心跳不能永远「识别中 0/17」，落盘失败不许静默。

判据：
- 引擎没给 stage 名时，只要带了 pipeline，也要拼进人话（链路 · 已回 i/N）；
- route 落盘失败必须留一行 logger.warning，不能再 ``except: pass``；
- 失败账本支持机器可读 code（pdf_crash 靠它被机器认出来）。

运行：`.venv/Scripts/python.exe -m unittest tests.test_ingest_progress_visibility`
"""

from __future__ import annotations

try:  # 录题后端已迁入插件：把模块名挂回历史路径供断言复用
    from tests import editor_v2_support  # noqa: F401
except ModuleNotFoundError:  # 直接按脚本路径运行时补一次仓库根
    import sys as _sys, pathlib as _path
    _sys.path.insert(0, str(_path.Path(__file__).resolve().parents[1]))
    from tests import editor_v2_support  # noqa: F401

import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.ingest import route as ingest_route  # noqa: E402


class BeatTextTest(unittest.TestCase):
    def test_pipeline_is_kept_when_engine_has_no_stage(self) -> None:
        text = ingest_route._beat_text(
            {"pipeline": "整题直转座", "recognize_progress": {}},
            "", 0, 17, 42)
        self.assertIn("整题直转座", text)
        self.assertIn("逐题识别：已回 0/17 题", text)

    def test_stage_branch_still_names_pipeline_and_stage(self) -> None:
        text = ingest_route._beat_text(
            {"stage": "ocr", "stage_text": "OCR 转写", "pipeline": "本地 OCR",
             "eta_text": "预计 2 分钟"},
            "", 3, 17, 42)
        self.assertIn("本地 OCR · OCR 转写", text)
        self.assertIn("已回 3/17", text)

    def test_no_pipeline_no_stage_speaks_questions(self) -> None:
        # P3：没有流水线名时也不许回落到「识别中 0/17」——按题报，带秒数。
        self.assertEqual(
            ingest_route._beat_text({}, "", 0, 17, 42),
            "逐题识别：已回 0/17 题，已用 42 秒")


class SaveRouteLoggingTest(unittest.TestCase):
    def test_write_failure_is_logged_not_swallowed(self) -> None:
        broken = mock.Mock()
        broken.read_batch_route.return_value = {}
        broken.set_batch_route.side_effect = RuntimeError("库锁住了")
        with self.assertLogs("app.core.ingest.route", level="WARNING") as captured:
            ingest_route.save_route(broken, "B-001", {"note": "x"})
        self.assertTrue(any("B-001" in line and "库锁住了" in line
                            for line in captured.output))


class LedgerCodeTest(unittest.TestCase):
    def test_failure_can_carry_machine_readable_code(self) -> None:
        ledger = ingest_route.new_ledger()
        ingest_route.ledger_failure(
            ledger, file="a.pdf", page_no=2, step="pdf_crash",
            reason="pdfium 崩了", detail="退出码 3", code="pdf_crash")
        entry = ledger["failures"][0]
        self.assertEqual(entry["code"], "pdf_crash")
        self.assertEqual(entry["step"], "pdf_crash")

    def test_plain_failure_keeps_old_shape(self) -> None:
        ledger = ingest_route.new_ledger()
        ingest_route.ledger_failure(
            ledger, file="a.md", page_no=1, step="落池", reason="写不进", detail="x")
        self.assertNotIn("code", ledger["failures"][0])


if __name__ == "__main__":
    unittest.main()
