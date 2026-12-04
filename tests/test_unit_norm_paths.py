# -*- coding: utf-8 -*-
"""识别/入库路径单位归一接线（#UNIT-NORM-04）。

所有路径的最终题目 dict 都从 ``intake.text._document`` 出：文字/Word 拆题、
本地 VLM、MinerU 云端/本地、云端 OCR/VLM 共用这一处归一。本模块用假传输层钉住：
stem 含 ``3cm`` 最终为 ``$3\\,\\mathrm{cm}$``、answer 原样、单字母冲突落
``unit_pending``、已有公式不重包、重复归一一字不变。

运行：``.venv/Scripts/python.exe -m unittest tests.test_unit_norm_paths``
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
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.ai.recognition import recognize as ai_recognize  # noqa: E402
from app.core.content import unit_norm  # noqa: E402
from app.core.ingest.intake import text as intake_text  # noqa: E402
from app.core.ingest.recognize import (  # noqa: E402
    ai as recognize_ai, mineru, mineru_local,
    mineru_whole, shared as recognize_shared, vlm_local,
)


def _editor(document: dict) -> dict:
    return (document.get("extensions") or {}).get("org.jiuzhang.editor") or {}


class CommonAssemblyTest(unittest.TestCase):
    """公共组装点：文字/Word/MinerU markdown 都走 _document。"""

    def test_01_build_documents_normalizes_once(self) -> None:
        documents, _w = intake_text.build_documents(
            "1. 长 3cm，且 $x=3$\n答案：5")
        self.assertEqual(len(documents), 1)
        document = documents[0]
        self.assertEqual(document["stem"], r"1. 长 $3\,\mathrm{cm}$，且 $x=3$")
        self.assertEqual(document["answer"]["final"], "5")
        self.assertNotIn("$3cm$", document["stem"])

    def test_02_second_normalize_is_a_noop(self) -> None:
        documents, _w = intake_text.build_documents("1. 长 3cm，速度 2m/s")
        pending: list[dict] = []
        again = unit_norm.normalize_question(documents[0], pending)
        self.assertEqual(again, documents[0])
        self.assertEqual(pending, [])

    def test_03_single_letter_conflict_lands_in_extensions(self) -> None:
        documents, _w = intake_text.build_documents("1. 已知 m>0，长 3m")
        pending = _editor(documents[0])["unit_pending"]
        self.assertEqual(pending[0]["kind"], "unit_conflict")
        self.assertIn("3m", documents[0]["stem"])

    def test_04_dollar_number_absorbs_unit_in_assembly(self) -> None:
        documents, _w = intake_text.build_documents(
            "1. 一根长 $3$ cm 的线段，面积 6cm²")
        self.assertEqual(
            documents[0]["stem"],
            r"1. 一根长 $3\,\mathrm{cm}$ 的线段，面积 $6\,\mathrm{cm^{2}}$")

    def test_05_cjk_unit_stays_text_in_assembly(self) -> None:
        documents, _w = intake_text.build_documents("1. 长 3 厘米")
        self.assertEqual(documents[0]["stem"], "1. 长 3" + "\u00a0" + "厘米")
        self.assertNotIn("$", documents[0]["stem"])


class VlmLocalPathTest(unittest.TestCase):
    def test_01_final_document_after_notation(self) -> None:
        payload = ('{"type":"fill_blank","stem":"长 3m，且 $x=3$",'
                   '"options":[],"answer":"3cm","solution":"面积 6m²"}')
        with mock.patch.object(vlm_local, "_chat",
                               return_value={"ok": True, "text": payload}):
            outcome = vlm_local.recognize_image(
                b"png", {"base_url": "http://127.0.0.1:1", "token": "t"})
        self.assertTrue(outcome["ok"])
        document = recognize_shared.document_from_ai(outcome["question"], {})
        self.assertEqual(document["stem"], r"长 $3\,\mathrm{m}$，且 $x=3$")
        self.assertEqual(document["solution"], r"面积 $6\,\mathrm{m^{2}}$")
        self.assertEqual(document["answer"]["final"], "3cm")

    def test_02_final_document_keeps_unit_pending(self) -> None:
        payload = ('{"type":"solution","stem":"已知 m>0，长 3m","options":[],'
                   '"answer":"","solution":""}')
        with mock.patch.object(vlm_local, "_chat",
                               return_value={"ok": True, "text": payload}):
            outcome = vlm_local.recognize_image(
                b"png", {"base_url": "http://127.0.0.1:1", "token": "t"})
        document = recognize_shared.document_from_ai(outcome["question"], {})
        self.assertEqual(_editor(document)["unit_pending"][0]["kind"],
                         "unit_conflict")


class CloudPathTest(unittest.IsolatedAsyncioTestCase):
    """云端 OCR/VLM 共用 _document；只打假传输层，真云未跑。"""

    async def test_01_cloud_ocr_run_fills_normalized_document(self) -> None:
        captured: dict = {}

        def save_back(item, document, batch_id, origin):
            captured["document"] = document
            captured["origin"] = origin
            return True

        question = {"stem": "长 3cm，且 $x=3$", "options": [], "answer": "5",
                    "solution": "", "type": "solution"}
        binding = SimpleNamespace(is_configured=True)
        item = {"question": {"source": {"question_no": "5"}, "images": []}}
        with mock.patch.object(recognize_ai.ai_center, "resolve_task",
                               return_value=binding), \
             mock.patch.object(recognize_shared, "first_image_uri",
                               return_value="/static/pending/a.png"), \
             mock.patch.object(ai_recognize, "recognize",
                               new=mock.AsyncMock(return_value={
                                   "ok": True, "question": question})), \
             mock.patch.object(recognize_shared, "save_back",
                               side_effect=save_back):
            outcome = await recognize_ai.run("B-1", [item], scope="all")
        self.assertTrue(outcome["ok"])
        document = captured["document"]
        self.assertEqual(captured["origin"], "ingest.ai_fill")
        self.assertEqual(document["stem"], r"长 $3\,\mathrm{cm}$，且 $x=3$")
        self.assertEqual(document["answer"]["final"], "5")

    async def test_02_cloud_vlm_question_via_document_from_ai(self) -> None:
        question = {"type": "solution", "stem": "已知 m>0，长 3m", "options": [],
                    "answer": "", "solution": ""}
        document = recognize_shared.document_from_ai(question, {})
        self.assertEqual(_editor(document)["unit_pending"][0]["kind"],
                         "unit_conflict")


class MineruPathTest(unittest.IsolatedAsyncioTestCase):
    """MinerU 云端/本地都回 markdown，再由 build_documents 出最终题目。"""

    MARKDOWN = "7. 一根长 3cm 的线段，面积 6cm²\n答案：3cm"

    def _fake_save(self, captured: dict):
        def save_back(item, document, batch_id, origin):
            captured["document"] = document
            captured["origin"] = origin
            return True
        return save_back

    async def test_01_cloud_batch_normalizes(self) -> None:
        captured: dict = {}
        item = {"question": {"source": {"question_no": "7"}, "images": []}}
        binding = SimpleNamespace(base_url="http://fake", api_key="k", model="mineru")
        with mock.patch.object(recognize_shared, "item_image_bytes",
                               return_value=b"png"), \
             mock.patch.object(mineru_whole, "try_whole",
                               new=mock.AsyncMock(return_value=None)), \
             mock.patch.object(mineru.mineru_batching, "extract_in_batches",
                               return_value=[{"ok": True,
                                              "markdown": self.MARKDOWN}]), \
             mock.patch.object(recognize_shared, "save_back",
                               side_effect=self._fake_save(captured)):
            outcome = await mineru.run("B-2", [item], [0], binding, {})
        self.assertTrue(outcome["ok"])
        document = captured["document"]
        self.assertEqual(captured["origin"], "ingest.mineru")
        self.assertIn(r"$3\,\mathrm{cm}$", document["stem"])
        self.assertEqual(document["answer"]["final"], "3cm")
        self.assertNotIn("$3cm$", document["stem"])

    async def test_02_local_mineru_normalizes(self) -> None:
        captured: dict = {}
        item = {"question": {"source": {"question_no": "7"}, "images": []}}
        with mock.patch.object(recognize_shared, "item_image_bytes",
                               return_value=b"png"), \
             mock.patch.object(mineru_local, "parse_image",
                               return_value={"ok": True,
                                             "markdown": self.MARKDOWN}), \
             mock.patch.object(recognize_shared, "save_back",
                               side_effect=self._fake_save(captured)):
            outcome = await mineru_local.run(
                "B-3", [item], [0], {"base_url": "http://fake", "token": "t"}, {})
        self.assertTrue(outcome["ok"])
        document = captured["document"]
        self.assertEqual(captured["origin"], "ingest.mineru_local")
        self.assertIn(r"$3\,\mathrm{cm}$", document["stem"])
        self.assertEqual(document["answer"]["final"], "3cm")


if __name__ == "__main__":
    unittest.main()
