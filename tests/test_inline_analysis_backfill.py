# -*- coding: utf-8 -*-
"""解析版试卷（题干+答案+解析同块/同页）整卷回填回归（B-065/049/052）。

钉住四件事：
1. 解析版题块里的【答案】【解析】不再触发「答案区截断」把后面题目全丢掉；
   题干只留题面，答案解析按题号拼回 tail 交给 solutions 回填；
2. OCR 粘连题号（``3.2024年``、``20.1. 已知``、同行下一题、11 读成 1）能拆回；
3. 无【】标记的逐题解析（``1. A …`` / ``12. $…$ …`` / ``15. 解：…``）与
   OCR ``0.``（第 19 题）按题型证据解析；解析里的「故选：X」可补选择题答案；
4. 本地切题被门禁清空但整卷已发云时，仍按云端题单建题（不再只暂存落 0 题）。
只读临时数据目录：不读、不写生产库，不联网。
"""

from __future__ import annotations

try:  # 录题后端已迁入插件：把模块名挂回历史路径供断言复用
    from tests import editor_v2_support  # noqa: F401
except ModuleNotFoundError:  # 直接按脚本路径运行时补一次仓库根
    import sys as _sys, pathlib as _path
    _sys.path.insert(0, str(_path.Path(__file__).resolve().parents[1]))
    from tests import editor_v2_support  # noqa: F401

import asyncio
import base64
import os
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core import config  # noqa: E402
from app.core.ingest import service as ingest  # noqa: E402
from app.core.ingest.intake import solutions  # noqa: E402
from app.core.ingest.recognize import (  # noqa: E402
    guards, mineru_extract, mineru_whole, shared as recognize_shared,
    whole_anchor)
from app.core.pending import service  # noqa: E402

INLINE_MARKDOWN = """## 一、单选题（本题共2小题）

1. 已知集合 $A=\\{1,2\\}$，则其子集个数为（ ） A. 2 B. 3 C. 4 D. 8
【答案】C
【解析】
【分析】按子集定义列举即可。
【详解】子集有 $\\varnothing,\\{1\\},\\{2\\},\\{1,2\\}$ ，故选：C.

2. 若 $x+1=3$，则 $x=$（ ） A. 1 B. 2 C. 3 D. 4
【答案】B
【解析】移项得 $x=2$. 故选：B.

## 二、填空题

3. 若 $2x=4$，则 $x=$ ______ .【答案】2
【解析】两边同除以 $2$ 得 $2$.
"""

GLUED_MARKDOWN = """# 某中学高一期中数学试题
试题说明：1、本试题满分 150 分.
2、请将答案填写在答题卡上.
## 一、单项选择题
1. 已知 $a=1$，则 $a+1=$（ ） A. 1 B. 2 C. 3 D. 4
【答案】B
【解析】代入得 $2$.
3.2024年某校统计，若 $x=2$，则 $x^2=$（ ） A. 2 B. 4 C. 6 D. 8
【答案】B
【解析】$2^2=4$.
10. 题干十（ ） A. 1 B. 2 C. 3 D. 4
【答案】A
【解析】选 A.
1. 题干十一（ ） A. 1 B. 2 C. 3 D. 4
【答案】A
【解析】选 A.
12. 题干十二（ ） A. 1 B. 2 C. 3 D. 4
【答案】A
【解析】选 A.
"""

EMBEDDED_MARKDOWN = """3. 已知 $x=1$，则 $x+1=$（ ） A. 1 B. 2 C. 3 D. 4
【答案】B
【详解】代入得 $2$. 故选：B. $x$ 4. 下列函数中为奇函数的是（ ） A. $x$ B. $x^2$ C. $x^3$ D. $1$
【答案】C
【解析】$x^3$ 是奇函数. 故选：C.
"""


class InlineAnalysisSplitTest(unittest.TestCase):
    def test_inline_answers_keep_all_stems_and_backfill_entries(self) -> None:
        parsed, tail = mineru_whole.split_with_tail_kinds(INLINE_MARKDOWN)
        self.assertEqual([number for number, _text, _kind in parsed], [1, 2, 3])
        for _number, text, _kind in parsed:
            self.assertNotIn("【答案】", text)
            self.assertNotIn("【解析】", text)
        self.assertTrue(tail.startswith("1. 【答案】C"))
        kinds = {"1": "choice", "2": "choice", "3": "fill"}
        entries = solutions.parse(
            tail, detailed=True, max_no=3,
            kinds={int(k): v for k, v in kinds.items()})
        self.assertEqual(entries[1].answer, "C")
        self.assertIn("子集", entries[1].solution)
        self.assertEqual(entries[2].answer, "B")
        self.assertEqual(entries[3].answer, "2")
        self.assertIn("两边同除以", entries[3].solution)

    def test_loose_heads_and_instruction_lines_split_cleanly(self) -> None:
        parsed, _tail = mineru_whole.split_with_tail_kinds(GLUED_MARKDOWN)
        self.assertEqual([number for number, _text, _kind in parsed],
                         [1, 3, 10, 11, 12])
        first = next(text for number, text, _kind in parsed if number == 1)
        self.assertNotIn("满分 150 分", first)
        third = next(text for number, text, _kind in parsed if number == 3)
        self.assertIn("2024年某校统计", third)
        eleventh = next(text for number, text, _kind in parsed if number == 11)
        self.assertIn("题干十一", eleventh)

    def test_embedded_next_head_is_split_out_of_previous_block(self) -> None:
        parsed, _tail = mineru_whole.split_with_tail_kinds(EMBEDDED_MARKDOWN)
        self.assertEqual([number for number, _text, _kind in parsed], [3, 4])
        third = next(text for number, text, _kind in parsed if number == 3)
        fourth = next(text for number, text, _kind in parsed if number == 4)
        self.assertNotIn("下列函数中为奇函数", third)
        self.assertIn("下列函数中为奇函数", fourth)


class UnmarkedAnswerParseTest(unittest.TestCase):
    def test_choice_fill_solution_without_markers_and_ocr_zero(self) -> None:
        tail = (
            "1. A 因为 $A\\cap B=\\{1\\}$，故选：A.\n\n"
            "8. B 由解析式知函数递减，选 B.\n\n"
            "9. BC 因为选项 A 错误，故选：BC.\n\n"
            "12. $12\\pi cm^2$ 弧长为 $2\\pi$ 的弧所对圆心角为 $\\frac{\\pi}{6}$.\n\n"
            "15. 解：(1) 当 $a=4$ 时，$A\\cap B=\\{x\\mid 1\\le x\\le 6\\}$.\n\n"
            "18. 解：(1) 由题意得 $x=1$.\n\n"
            "0. 解：(1) 由题意得 $y=2$.\n"
        )
        kinds = {1: "choice", 8: "choice", 9: "choice", 12: "fill",
                 15: "solution", 18: "solution", 19: "solution"}
        entries = solutions.parse(tail, detailed=True, max_no=19, kinds=kinds)
        self.assertEqual(entries[1].answer, "A")
        self.assertEqual(entries[8].answer, "B")
        self.assertEqual(entries[9].answer, "BC")
        self.assertEqual(entries[12].answer, "$12\\pi cm^2$")
        self.assertIn("弧长", entries[12].solution)
        self.assertIn("$A\\cap B", entries[15].solution)
        self.assertIn("$x=1$", entries[18].solution)
        self.assertIn("$y=2$", entries[19].solution)
        self.assertNotIn("$y=2$", entries[18].solution)

    def test_choice_answer_derived_from_conclusion_when_marker_missing(self) -> None:
        tail = (
            "6. 【分析】由 $x>0$ 得 $2x+8y\\ge 8\\sqrt{xy}$.\n"
            "【详解】所以 $xy\\ge 64$，故选：D.\n"
        )
        entries = solutions.parse(tail, detailed=True, max_no=6,
                                  kinds={6: "choice"})
        self.assertEqual(entries[6].answer, "D")
        self.assertIn("$xy\\ge 64$", entries[6].solution)


class InlineGuardTest(unittest.TestCase):
    def test_inline_answer_region_kept_when_backed_by_line_head(self) -> None:
        entries = [{
            "page": 1, "width": 1000, "height": 1400,
            "regions": [
                {"no": 1, "label": "1.", "text": "1. 已知集合\n【答案】C\n【解析】"},
                {"no": 2, "label": "2.", "text": "2. 故选：B."},
            ],
        }]
        lines = {1: [
            {"text": "1. 已知集合 $A=\\{1,2\\}$"},
            {"text": "【答案】C"},
            {"text": "2. 故选：B."},
        ]}
        stats: dict[str, Any] = {}
        guards.apply_chain_guards(entries, lines, stats=stats)
        self.assertEqual([r["no"] for r in entries[0]["regions"]], [1])
        self.assertEqual(stats.get("blocks"), 1)

    def test_instruction_lines_ignored_by_line_evidence(self) -> None:
        lines = [
            {"text": "试题说明：1、本试题满分 150 分."},
            {"text": "2、请将答案填写在答题卡上."},
            {"text": "一、单项选择题"},
            {"text": "1. 已知 $a=1$."},
        ]
        starts, heads, _bad = guards._line_evidence({1: lines}, 1)
        self.assertEqual(starts, [1])
        self.assertEqual(heads, [1])


class AnswerOnlyMarkdownTest(unittest.IsolatedAsyncioTestCase):
    async def test_answer_sheet_without_stems_reports_explicit_reason(self) -> None:
        markdown = (
            "## 数学试卷参考答案\n\n"
            "1. 【答案】B【详解】由集合运算得 B.\n\n"
            "2. 【答案】C【解析】移项即可.\n"
        )
        route: dict[str, Any] = {}
        decision = {"ok": True, "name": "答案.pdf", "data": b"%PDF", "pages": 2}
        binding = SimpleNamespace(base_url="https://mineru.test", api_key="k",
                                  model="mineru")
        with mock.patch.object(mineru_extract, "extract_batch",
                               return_value=[{"ok": True, "markdown": markdown}]), \
                mock.patch.object(mineru_whole.ai_backfill, "mode",
                                  return_value="rule"), \
                mock.patch.object(mineru_whole, "document_of_with_images") as build, \
                mock.patch.object(recognize_shared, "save_back") as save:
            result = await mineru_whole._run_whole(
                "B-058", [], [], binding, route, None, decision)
        self.assertFalse(result["ok"])
        self.assertIn("只有答案/解析", result["detail"])
        self.assertIn("没有题干", result["detail"])
        build.assert_not_called()
        save.assert_not_called()
        reasons = " ".join(str(entry.get("reason") or "")
                           for entry in route.get("failures") or [])
        self.assertIn("只有答案/解析", reasons)


class _IsolatedPdfCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self._saved_env = os.environ.get("JZO_DATA_DIR")
        self._saved_ws = config.settings.workspace_id
        os.environ["JZO_DATA_DIR"] = self.tmp.name
        config.settings.workspace_id = None
        self.addCleanup(self._restore)

    def _restore(self) -> None:
        if self._saved_env is None:
            os.environ.pop("JZO_DATA_DIR", None)
        else:
            os.environ["JZO_DATA_DIR"] = self._saved_env
        config.settings.workspace_id = self._saved_ws
        self.tmp.cleanup()


class _FakePrefetch:
    def __init__(self, markdown: str, body: bytes, pages: int = 2) -> None:
        self.decision = {"ok": True, "name": "解析版.pdf", "data": body,
                         "pages": pages}
        self.binding = None
        self.markdown = markdown

    def drain(self) -> list[dict[str, Any]]:
        return []

    async def settle(self, on_stage: Any = None) -> dict[str, Any]:
        return {"ok": True, "markdown": self.markdown}


class CloudFallbackWhenLocalSplitEmptyTest(_IsolatedPdfCase):
    """自动切题关闭后仍按整卷 Markdown 题单建题，而不是 0 题。"""

    def test_empty_regions_still_build_questions_from_whole_markdown(self) -> None:
        body = b"%PDF-1.7 parse-edition"
        staged = ingest.stage_ingest([{
            "name": "解析版.pdf",
            "data_url": "data:application/pdf;base64,"
                        + base64.b64encode(body).decode("ascii"),
        }])
        batch_id = staged["batch_id"]
        pages = [{"name": "pimg_page0001.png",
                  "uri": "/static/pending/pimg_page0001.png", "page": 1,
                  "width": 1654, "height": 2339,
                  "regions": [{"no": 1, "x": 10.0, "y": 20.0,
                               "w": 300.0, "h": 120.0}]}]
        fake = _FakePrefetch(INLINE_MARKDOWN, body, pages=1)
        with mock.patch.object(ingest.page_render, "build_pages",
                               return_value=(pages, [1], [])), \
                mock.patch.object(ingest.page_render, "pdf_text_health",
                                  return_value={}), \
                mock.patch.object(ingest.layout_router, "run_scan") as run_scan, \
                mock.patch.object(ingest, "auto_split_pages") as auto_split, \
                mock.patch.object(ingest.whole_prefetch, "start",
                                  return_value=fake), \
                mock.patch.object(ingest.whole_prefetch, "take",
                                  return_value=fake), \
                mock.patch.object(ingest.whole_prefetch, "discard"), \
                mock.patch.object(service, "set_batch_pages") as set_pages:
            asyncio.run(ingest.run_ingest_jobs(batch_id, [{
                "pending_id": "", "name": "解析版.pdf", "data": body,
                "page_only": True,
            }]))
        run_scan.assert_not_called()
        auto_split.assert_not_called()
        set_pages.assert_called_once_with(batch_id, pages)
        self.assertNotIn("regions", pages[0], "自动题块框不许写进新批次")
        items = service.list_batch_questions(batch_id).get("items") or []
        self.assertEqual(len(items), 3)
        questions = [item.get("question") or {} for item in items]
        self.assertEqual([str((q.get("source") or {}).get("question_no"))
                          for q in questions], ["1", "2", "3"])
        for question in questions:
            self.assertNotIn("【答案】", str(question.get("stem") or ""))
            self.assertNotIn("【解析】", str(question.get("stem") or ""))
        first_answer = questions[0].get("answer") or {}
        self.assertEqual(first_answer.get("final"), "C")
        self.assertEqual((questions[1].get("answer") or {}).get("final"), "B")
        self.assertEqual((questions[2].get("answer") or {}).get("content"), "2")
        self.assertTrue(str(questions[0].get("solution") or "").strip())
        route = service.list_batch_questions(batch_id).get("route") or {}
        self.assertIn("已按云端题单建 3 题", str(route.get("note") or ""))


if __name__ == "__main__":
    unittest.main()
