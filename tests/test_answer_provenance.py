"""答案来源三档（2026-12-08）：`original` / `solution` / `ai_solved`，无标记＝未知。

三条链路各一条断言：

1. 答案页回填（`answer_join.apply`）→ `original`；
2. 从解析里抽（`answer_extract.apply`）→ `solution`（既有行为，这里盯住取值）；
3. 单题 AI 识别 / 解题 / 重认与批量 AI（`ai.recognition.recognize` 与
   `ingest.recognize.shared.document_from_ai`）→ 有答案才挂 `ai_solved`。

外加两条「不猜」的护栏：历史数据（无标记）不被补标记，认不出的取值不冒充已知来源。
只跑纯函数与假客户端：不联网、不碰真实 `data/`。

运行：`.venv/Scripts/python.exe -m unittest tests.test_answer_provenance`
"""

from __future__ import annotations

try:
    from tests import editor_v2_support  # noqa: F401
except ModuleNotFoundError:  # 直接按脚本路径运行时补一次仓库根
    import pathlib as _path
    import sys as _sys

    _sys.path.insert(0, str(_path.Path(__file__).resolve().parents[1]))
    from tests import editor_v2_support  # noqa: F401

import asyncio
import base64
import unittest
from unittest import mock

from app.core import wire
from app.core.ai.platform import center as ai_center
from app.core.ai.recognition import recognize as ai_recognize
from app.core.ingest import answer_extract, answer_join
from app.core.ingest.recognize import shared as recognize_shared

NS = "org.jiuzhang.editor"
IMAGE = "data:image/png;base64," + base64.b64encode(b"\x89PNG\r\n\x1a\nfake").decode("ascii")
OCR_BINDING = ai_center.TaskBinding(
    task="ocr", account_id="acc_0000000000", name="阿里",
    base_url="https://gateway.test/v1", api_key="fixture-key", model="qwen-vl-max",
)
SOLVE_BINDING = ai_center.TaskBinding(
    task="solve", account_id="acc_0000000001", name="解题档",
    base_url="https://gateway.test/v1", api_key="fixture-key", model="qwen-max",
)


def _options(letters: str = "ABCD") -> list[dict[str, str]]:
    return [{"key": letter, "content": letter.lower()} for letter in letters]


def _item(number: int, kind: str = "single_choice", answer=None,
          solution=None) -> dict:
    document = {"stem": "题干 %d" % number, "type": kind,
                "source": {"question_no": str(number)}}
    if kind in ("single_choice", "multiple_choice"):
        document["options"] = _options()
    if answer is not None:
        document["answer"] = answer
    if solution is not None:
        document["solution"] = solution
    return {"id": "p%d" % number, "page_no": 1, "origin": "ingest.auto_split",
            "assets": [], "question": document}


def _marker(document: dict) -> str:
    """题目挂的答案来源；没有就是空串（＝未知）。"""
    return str(((document.get("extensions") or {}).get(NS) or {}).get("answer_from") or "")


def _chat(content: str):
    async def fake(_self, **_kwargs):
        return {"content": content, "mock": False, "model": "fixture"}

    return fake


class ProvenanceMarkerTest(unittest.TestCase):
    """标记本身的三条硬规矩：取值闭集、读得出、认不出不冒充。"""

    def test_01_three_documented_values(self) -> None:
        self.assertEqual(answer_extract.ANSWER_FROM_VALUES,
                         ("original", "solution", "ai_solved"))
        self.assertEqual(answer_extract.SOURCE_MARKER, "solution")

    def test_01b_task_type_routes_the_source(self) -> None:
        """识别/转写 = original；解题与认不出的任务 = ai_solved（保守）。"""
        for task in ("ocr", "OCR", " recognize ", "transcribe", "vlm"):
            with self.subTest(task=task):
                self.assertEqual(answer_extract.source_for_task(task), "original")
        for task in ("solve", "meta", "mineru", "", None, "unknown"):
            with self.subTest(task=task):
                self.assertEqual(answer_extract.source_for_task(task), "ai_solved")

    def test_02_mark_then_read_roundtrip(self) -> None:
        document = {"stem": "题", "answer": {"kind": "text", "final": "2"}}
        self.assertEqual(answer_extract.answer_source(document), "")
        for value in answer_extract.ANSWER_FROM_VALUES:
            with self.subTest(value=value):
                self.assertEqual(
                    answer_extract.mark_answer_source(document, value), value)
                self.assertEqual(answer_extract.answer_source(document), value)

    def test_03_unknown_value_is_never_written(self) -> None:
        document = {"stem": "题"}
        for value in ("AI", "ai", "orignal", "", None):
            with self.subTest(value=value):
                self.assertEqual(
                    answer_extract.mark_answer_source(document, value), "")
                self.assertEqual(_marker(document), "")
                self.assertEqual(answer_extract.answer_source(document), "")

    def test_04_unknown_stored_value_reads_as_no_marker(self) -> None:
        document = {"stem": "题",
                    "extensions": {NS: {"answer_from": "generated"}}}
        self.assertEqual(answer_extract.answer_source(document), "")
        # 既存的怪值不删也不改：底座不改写插件私有数据，读的一侧当未知。
        self.assertEqual(_marker(document), "generated")


class AnswerPageBackfillTest(unittest.TestCase):
    """链路一：答案页（原卷/答案页直接给的）→ `original`。"""

    def _apply(self, document, answer: str, kind_hint=None) -> list[dict]:
        items = [{"id": "p1", "page_no": 1, "origin": "ingest.auto_split",
                  "assets": [], "question": document}]
        records = [{"no": 1, "answer": answer}]
        warnings: list[str] = []
        plan = answer_join.plan(items, records, warnings)
        changed = answer_join.apply(items, plan, warnings)
        if kind_hint:
            self.assertEqual(kind_hint, len(changed), warnings)
        return changed

    def test_choice_answer_is_original(self) -> None:
        document = {"stem": "题", "type": "single_choice",
                    "options": _options(), "source": {"question_no": "1"}}
        changed = self._apply(document, "B", kind_hint=1)
        self.assertEqual(changed[0]["question"]["answer"]["choice_keys"], ["B"])
        self.assertEqual(_marker(document), "original")
        self.assertEqual(answer_extract.answer_source(document), "original")

    def test_fill_blank_answer_is_original(self) -> None:
        document = {"stem": "填空", "type": "fill_blank",
                    "source": {"question_no": "1"}}
        changed = self._apply(document, "2", kind_hint=1)
        self.assertEqual(changed[0]["question"]["answer"]["final"], "2")
        self.assertEqual(_marker(document), "original")

    def test_solution_page_text_goes_to_solution_without_answer_marker(self) -> None:
        document = {"stem": "解答", "type": "solution",
                    "source": {"question_no": "1"}}
        changed = self._apply(document, "解：由题意得 $x=1$，故答案为 $1$。", kind_hint=1)
        self.assertEqual(changed[0]["question"].get("answer"), None)
        self.assertIn("解：", changed[0]["question"]["solution"])
        self.assertEqual(_marker(document), "")

    def test_existing_valid_answer_is_not_overwritten_and_not_marked(self) -> None:
        document = {"stem": "题", "type": "single_choice", "options": _options(),
                    "answer": {"kind": "choice", "choice_keys": ["A"], "final": "A"},
                    "source": {"question_no": "1"}}
        changed = self._apply(document, "B", kind_hint=0)
        self.assertEqual(changed, [])
        self.assertEqual(document["answer"]["choice_keys"], ["A"])
        self.assertEqual(_marker(document), "")


class SolutionExtractTest(unittest.TestCase):
    """链路二：从解析文字里抽 → `solution`（既有口径，这里盯住不被三档改坏）。"""

    def test_choice_extract_marks_solution(self) -> None:
        document = {"type": "single_choice", "options": _options(),
                    "solution": "由题意 $x=1$，故选 B。"}
        note = answer_extract.apply(document)
        self.assertIsNotNone(note)
        self.assertEqual(note["answer_from"], "solution")
        self.assertEqual(document["answer"]["final"], "B")
        self.assertEqual(_marker(document), "solution")

    def test_no_existing_answer_means_no_marker(self) -> None:
        """历史数据：解析里抽不出答案就留空，绝不给它补一个来源。"""
        document = {"type": "fill_blank", "solution": "由条件可得一个结果。"}
        self.assertIsNone(answer_extract.apply(document))
        self.assertEqual(_marker(document), "")
        self.assertNotIn("answer", document)


class AiRecognitionTest(unittest.TestCase):
    """链路三/四：识别转写 → `original`；解题 → `ai_solved`；没答案就不挂。"""

    def _recognize(self, payload: dict, binding=OCR_BINDING):
        with mock.patch.object(ai_center, "resolve_task", return_value=binding), \
                mock.patch.object(ai_recognize.OpenAICompatibleProvider, "chat_completion",
                                  _chat(wire.dumps(payload, ensure_ascii=False))):
            return asyncio.run(ai_recognize.recognize([IMAGE], {}, "ocr"))

    def _solve(self, content: str, context=None, binding=SOLVE_BINDING):
        base = {"type": "fill_blank", "options": [],
                "stem": "若方程两根为 $x_1,x_2$，且 $m_1 m_2=1$，求 $x_1+x_2$。"}
        base.update(context or {})
        with mock.patch.object(ai_center, "resolve_task", return_value=binding), \
                mock.patch.object(ai_recognize.OpenAICompatibleProvider, "chat_completion",
                                  _chat(content)):
            return asyncio.run(ai_recognize.recognize([], base, "solve"))

    def test_01_recognized_answer_is_original(self) -> None:
        """识别只是把图上印的答案读下来：来源仍是原卷，不许写成 ai_solved。"""
        result = self._recognize({
            "type": "single_choice",
            "stem": "函数 $f(x)=x^2$ 的导数是（  ）",
            "options": [{"key": "A", "content": "$x$"}, {"key": "B", "content": "$2x$"}],
            "answer": "B",
            "solution": "由幂函数求导公式得 $f'(x)=2x$。",
            "question_no": "7",
        })
        self.assertTrue(result["ok"], result)
        self.assertEqual(_marker(result["question"]), "original")
        self.assertEqual(result["question"]["answer"], "B")
        # 答案正文里不许掺进来源字样。
        self.assertNotIn("original", result["source"])

    def test_02_recognized_without_answer_has_no_marker(self) -> None:
        result = self._recognize({
            "type": "solution",
            "stem": "求证：$a=b$。",
            "answer": "",
            "solution": "由条件推出。",
        })
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["question"]["answer"], "")
        self.assertEqual(_marker(result["question"]), "")
        self.assertEqual(answer_extract.answer_source(result["question"]), "")

    def test_03_solved_answer_is_ai_solved(self) -> None:
        result = self._solve("由韦达定理得 $x_1+x_2=5$。\n答案：5")
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["question"]["answer"], "5")
        self.assertEqual(_marker(result["question"]), "ai_solved")

    def test_04_document_from_ai_routes_by_task(self) -> None:
        """批量 AI 补与审核重认都走 document_from_ai：转写算 original，分不清才 ai_solved。"""
        payload = {
            "type": "fill_blank", "stem": "填空 $\\fillin$", "answer": "3",
            "options": [], "solution": "由 $x+1=4$ 得 $x=3$。",
        }
        from_ocr = recognize_shared.document_from_ai(payload, {}, task="ocr")
        self.assertEqual(_marker(from_ocr), "original")
        self.assertEqual(from_ocr["answer"]["final"], "3")
        unknown = recognize_shared.document_from_ai(payload, {})
        self.assertEqual(_marker(unknown), "ai_solved", "认不出任务类型时保守按 AI 推算")
        solved = recognize_shared.document_from_ai(payload, {}, task="solve")
        self.assertEqual(_marker(solved), "ai_solved")

    def test_05_document_from_ai_without_answer_has_no_marker(self) -> None:
        document = recognize_shared.document_from_ai({
            "type": "solution", "stem": "求证：$a=b$。", "answer": "",
            "options": [], "solution": "由条件推出。",
        }, {}, task="ocr")
        self.assertEqual(_marker(document), "")
        self.assertEqual(document.get("extensions") or {}, {})


class NoGuessTest(unittest.TestCase):
    """历史数据护栏：既有的答案保持无标记，任何链路都不许按「像 AI」补一个。"""

    def test_existing_answer_without_marker_stays_unknown(self) -> None:
        document = {"stem": "题", "type": "single_choice", "options": _options(),
                    "answer": {"kind": "choice", "choice_keys": ["C"], "final": "C"},
                    "solution": "故选 C。", "source": {"question_no": "1"}}
        self.assertIsNone(answer_extract.apply(document))
        items = [{"id": "p1", "page_no": 1, "origin": "ingest.auto_split",
                  "assets": [], "question": document}]
        plan = answer_join.plan(items, [], [])
        self.assertEqual(answer_join.apply(items, plan, []), [])
        self.assertEqual(_marker(document), "")


if __name__ == "__main__":
    unittest.main()
