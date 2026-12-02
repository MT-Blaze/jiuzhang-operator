"""单题 AI 识别契约：方案 A 套壳、失败不抛栈、题图路径白名单。

运行：``.venv/Scripts/python.exe -m unittest tests.test_ai_recognize``
"""

from __future__ import annotations

try:  # 录题后端已迁入插件：把模块名挂回历史路径供断言复用
    from tests import editor_v2_support  # noqa: F401
except ModuleNotFoundError:  # 直接按脚本路径运行时补一次仓库根
    import sys as _sys, pathlib as _path
    _sys.path.insert(0, str(_path.Path(__file__).resolve().parents[1]))
    from tests import editor_v2_support  # noqa: F401

import sys as _sys
from pathlib import Path as _path

_sys.path.insert(0, str(_path(__file__).resolve().parents[1]))


import asyncio
import base64
import unittest
from unittest import mock

from app.core import wire
from app.core.ai.platform import center as ai_center
from app.core.ai.recognition import recognize as ai_recognize
from app.core.ai.recognition.exam_source import build_exam_source
from app.core.ingest.recognize import shared as recognize_shared
from app.core.ingest.recognize import vlm_local
from app.core.ingest.intake import media

IMAGE = "data:image/png;base64," + base64.b64encode(b"\x89PNG\r\n\x1a\nfake").decode("ascii")
BINDING = ai_center.TaskBinding(
    task="ocr", account_id="acc_0000000000", name="阿里",
    base_url="https://gateway.test/v1", api_key="fixture-key", model="qwen-vl-max",
)


def _chat(content: str):
    async def fake(self, **_kwargs):
        return {"content": content, "mock": False, "model": "qwen-vl-max"}

    return fake


class ExamSourceTest(unittest.TestCase):
    def test_choice_wrapping(self) -> None:
        source = build_exam_source({
            "type": "single_choice", "stem": "已知 $x=1$", "answer": "B",
            "solution": "代入即可", "options": [
                {"key": "A", "content": "0"}, {"key": "B", "content": "$1$"},
            ],
        })
        self.assertIn("\\begin{question}", source)
        self.assertIn("已知 $x=1$\\paren", source)
        self.assertIn("\\begin{choices}", source)
        self.assertIn("  \\item $1$", source)
        self.assertIn("\\begin{solution}\n答案：B\n代入即可\n\\end{solution}", source)

    def test_multi_adds_marker_and_duplicate_bracket_is_merged(self) -> None:
        source = build_exam_source({
            "type": "multiple_choice", "stem": "下列正确的是（  ）（ ）", "answer": "AB",
            "options": [{"key": "A", "content": "a"}, {"key": "B", "content": "b"}],
        })
        self.assertIn("（多选）", source)
        self.assertEqual(source.count("\\paren"), 1)

    def test_solution_uses_problem_env(self) -> None:
        source = build_exam_source({"type": "solution", "stem": "求证 $a=b$", "answer": "略"})
        self.assertTrue(source.startswith("\\begin{problem}"))
        self.assertIn("答案：略", source)

    def test_delimiters_are_normalized_before_wrapping(self) -> None:
        """模型给的 \\(...\\) / \\[...\\] 不许原样落进源码，必须归一成 $ / $$。"""
        source = build_exam_source({
            "type": "solution",
            "stem": r"求 \[x=1\] 的值",
            "answer": r"\(2\)",
            "solution": r"代入 \(x=1\) 得 \(y=2\)。",
        })
        self.assertIn("$$x=1$$", source)
        self.assertIn("答案：$2$", source)
        self.assertIn("代入 $x=1$ 得 $y=2$。", source)
        self.assertNotIn(r"\(", source)
        self.assertNotIn(r"\[", source)


class RecognizeTest(unittest.TestCase):
    def _run(self, content: str, images=None, context=None, task="ocr", binding=BINDING):
        with mock.patch.object(ai_center, "resolve_task", return_value=binding), \
                mock.patch.object(ai_recognize.OpenAICompatibleProvider, "chat_completion",
                                  _chat(content)):
            return asyncio.run(ai_recognize.recognize(images or [IMAGE], context or {}, task))

    def _run_sequence(self, contents: list[str], binding=BINDING):
        messages: list[str] = []

        async def fake(_self, **kwargs):
            index = min(len(messages), len(contents) - 1)
            messages.append(str(kwargs.get("user_message") or ""))
            return {"content": contents[index], "mock": False, "model": "qwen-vl-max"}

        with mock.patch.object(ai_center, "resolve_task", return_value=binding), \
                mock.patch.object(ai_recognize.OpenAICompatibleProvider, "chat_completion",
                                  fake):
            result = asyncio.run(ai_recognize.recognize([IMAGE], {}, "ocr"))
        return result, messages

    def test_01_structured_answer_is_wrapped_by_base_code(self) -> None:
        document = {
            "type": "single_choice",
            "stem": "函数 $f(x)=x^2$ 的导数是（  ）",
            "options": [{"key": "A", "content": "$x$"}, {"key": "B", "content": "$2x$"}],
            "answer": "B",
            "solution": "由幂函数求导公式 $f'(x)=2x$。",
            "question_no": "7",
            "difficulty": "L2",
        }
        result = self._run("```json\n" + wire.dumps(document, ensure_ascii=False) + "\n```")
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["question"]["type"], "single_choice")
        self.assertEqual(result["question"]["question_no"], "7")
        self.assertIn("\\begin{question}", result["source"])
        self.assertIn("\\paren", result["source"])
        self.assertIn("\\begin{solution}\n答案：B", result["source"])
        self.assertFalse(result["mock"])

    def test_02_missing_assignment_is_structured_failure(self) -> None:
        empty = ai_center.TaskBinding("ocr", "", "", "", "", "")
        result = self._run("{}", binding=empty)
        self.assertFalse(result["ok"])
        self.assertIn("API 配置", result["detail"])

    def test_03_bad_json_is_reported_not_raised(self) -> None:
        result = self._run("抱歉，我看不清这张图")
        self.assertFalse(result["ok"])
        self.assertIn("JSON", result["detail"])

    def test_04_empty_stem_is_rejected(self) -> None:
        result = self._run(wire.dumps({"stem": "", "type": "solution"}))
        self.assertFalse(result["ok"])
        self.assertIn("题干", result["detail"])

    def test_05_image_path_whitelist(self) -> None:
        result = self._run("{}", images=["/static/pending/../../etc/passwd"])
        self.assertFalse(result["ok"])
        self.assertIn("非法", result["detail"])
        result = self._run("{}", images=["https://evil.test/a.png"])
        self.assertFalse(result["ok"])
        self.assertIn("本地工作区", result["detail"])

    def test_06_no_image_is_rejected_before_network(self) -> None:
        result = self._run("{}", images=[])
        self.assertFalse(result["ok"])
        self.assertIn("题图", result["detail"])

    def test_07_normalizer_requires_explicit_type_and_clamps_fields(self) -> None:
        with self.assertRaises(ai_recognize.type_guard.TypeUnresolved):
            ai_recognize.normalize_question(
                {"stem": "填空 $\\fillin$", "options": [], "answer": ["1", "2"]}, {})
        question = ai_recognize.normalize_question(
            {"type": "填空题", "stem": "填空 $\\fillin$", "options": [],
             "difficulty": "L9", "answer": ["1", "2"]},
            {"difficulty": "L3", "question_no": "12"},
        )
        self.assertEqual(question["type"], "fill_blank")
        self.assertEqual(question["answer"], "12")
        self.assertEqual(question["difficulty"], "L3")
        self.assertEqual(question["question_no"], "12")

    def test_08_returned_text_is_write_cleaned(self) -> None:
        """识别回来的正文必须过写库清洗：\\( \\) → $，相邻下标变量补 \\,。"""
        document = {
            "type": "solution",
            "stem": r"若 \(m_1 m_2\) 是方程两根，求 \(m_1+m_2\)。",
            "answer": r"\(5\)",
            "solution": r"由韦达定理 \[m_1+m_2=5\] 得证。",
        }
        result = self._run(wire.dumps(document, ensure_ascii=False))
        self.assertTrue(result["ok"], result)
        question = result["question"]
        self.assertEqual(question["stem"], r"若 $m_{1}\,m_{2}$ 是方程两根，求 $m_{1}+m_{2}$。")
        self.assertEqual(question["answer"], "$5$")
        self.assertEqual(question["solution"], r"由韦达定理 $$m_{1}+m_{2}=5$$ 得证。")
        self.assertIn(r"$m_{1}\,m_{2}$", result["source"])
        self.assertNotIn(r"\(", result["source"])
        self.assertNotIn(r"\[", result["source"])

    def test_09_ambiguous_type_retries_once_then_accepts_alias(self) -> None:
        base = {"stem": "下列正确的是（  ）", "answer": "A",
                "options": [{"key": "A", "content": "$1$"}, {"key": "B", "content": "$2$"}],
                "solution": "逐一判断。"}
        result, messages = self._run_sequence([
            wire.dumps({**base, "type": "选择题"}, ensure_ascii=False),
            wire.dumps({**base, "type": "单选题"}, ensure_ascii=False),
        ])
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["question"]["type"], "single_choice")
        self.assertEqual(len(messages), 2, "歧义题型只许重试一次")
        self.assertIn("题型重试", messages[1])

    def test_10_ambiguous_twice_needs_manual_review_not_unknown(self) -> None:
        payload = wire.dumps({
            "type": "选择题", "stem": "下列正确的是（  ）", "answer": "A",
            "options": [{"key": "A", "content": "$1$"}, {"key": "B", "content": "$2$"}],
        }, ensure_ascii=False)
        result, messages = self._run_sequence([payload, payload])
        self.assertEqual(len(messages), 2)
        self.assertFalse(result["ok"])
        self.assertEqual(result["code"], "TYPE_NEEDS_REVIEW")
        self.assertTrue(result["needs_review"])
        self.assertNotIn("question", result)
        self.assertNotIn("unknown", result["detail"])

    def test_11_illegal_type_retries_then_keeps_proof(self) -> None:
        document = {"stem": "求证：$a=b$。", "answer": "略", "solution": "由条件推出。"}
        result, messages = self._run_sequence([
            wire.dumps({**document, "type": "unknown"}, ensure_ascii=False),
            wire.dumps({**document, "type": "证明题"}, ensure_ascii=False),
        ])
        self.assertEqual(len(messages), 2)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["question"]["type"], "proof")
        self.assertTrue(result["source"].startswith("\\begin{problem}"))


class TypeGuardTest(unittest.TestCase):
    """五型白名单：别名可映射，歧义/非法值不猜；落库保留 AI 的合法题型。"""

    def test_01_common_chinese_aliases_map_to_five_codes(self) -> None:
        cases = {
            "单选题": "single_choice", "多选题": "multiple_choice",
            "填空题": "fill_blank", "解答题": "solution", "证明题": "proof",
        }
        options = [{"key": "A", "content": "1"}, {"key": "B", "content": "2"}]
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                choice = expected in ("single_choice", "multiple_choice")
                kind, reason = ai_recognize.type_guard.resolve_type(
                    raw, options=options if choice else (),
                    answer="AB" if expected == "multiple_choice" else "A")
                self.assertEqual(kind, expected, reason)

    def test_02_ambiguous_or_illegal_type_is_not_guessed(self) -> None:
        for raw in ("选择题", "choice", "unknown", "待定"):
            with self.subTest(raw=raw):
                kind, _reason = ai_recognize.type_guard.resolve_type(
                    raw, options=[{"key": "A", "content": "1"},
                                  {"key": "B", "content": "2"}], answer="A")
                self.assertIsNone(kind)

    def test_03_answer_structure_must_match_choice_type(self) -> None:
        options = [{"key": "A", "content": "1"}, {"key": "B", "content": "2"}]
        self.assertIsNone(ai_recognize.type_guard.resolve_type(
            "single_choice", options=options, answer="AB")[0])
        self.assertIsNone(ai_recognize.type_guard.resolve_type(
            "multiple_choice", options=options, answer="A")[0])

    def test_04_document_from_ai_keeps_proof(self) -> None:
        document = recognize_shared.document_from_ai({
            "type": "proof", "stem": "求证：$a=b$。", "answer": "略",
            "options": [], "solution": "由条件推出。",
        }, {})
        self.assertEqual(document["type"], "proof")
        with self.assertRaises(ValueError):
            recognize_shared.document_from_ai({"type": "unknown", "stem": "题"}, {})


SOLVE_BINDING = ai_center.TaskBinding(
    task="solve", account_id="acc_0000000001", name="解题档",
    base_url="https://gateway.test/v1", api_key="fixture-key", model="qwen-max",
)


class SolveTest(unittest.TestCase):
    """【解析本题】：只补答案与解析，题干与选项原样保留，不需要题图。"""

    def _run(self, content: str, context=None, binding=SOLVE_BINDING):
        with mock.patch.object(ai_center, "resolve_task", return_value=binding), \
                mock.patch.object(ai_recognize.OpenAICompatibleProvider, "chat_completion",
                                  _chat(content)):
            return asyncio.run(ai_recognize.recognize([], context or {}, "solve"))

    def test_01_answer_and_solution_are_merged_into_source(self) -> None:
        context = {
            "type": "single_choice",
            "stem": "函数 $f(x)=x^2$ 的导数是（  ）",
            "options": [{"key": "A", "content": "$x$"}, {"key": "B", "content": "$2x$"}],
            "answer": "",
            "question_no": "7",
        }
        result = self._run(wire.dumps({
            "answer": "B", "solution": "由幂函数求导公式得 $f'(x)=2x$。", "note": "直接求导",
        }, ensure_ascii=False), context)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["question"]["answer"], "B")
        self.assertEqual(result["question"]["stem"], context["stem"], "题干必须原样保留")
        self.assertEqual(len(result["question"]["options"]), 2)
        self.assertIn("\\begin{solution}\n答案：B", result["source"])
        self.assertIn("$2x$", result["source"])

    def test_02_missing_stem_is_rejected_before_network(self) -> None:
        result = self._run("{}", {"stem": ""})
        self.assertFalse(result["ok"])
        self.assertIn("题干", result["detail"])

    def test_03_missing_assignment_is_structured_failure(self) -> None:
        empty = ai_center.TaskBinding("solve", "", "", "", "", "")
        result = self._run("{}", {"stem": "求证 $a=b$"}, binding=empty)
        self.assertFalse(result["ok"])
        self.assertIn("API 配置", result["detail"])

    def test_04_empty_solution_is_a_failure_not_a_half_write(self) -> None:
        result = self._run(wire.dumps({"answer": "A", "solution": ""}), {"stem": "题干"})
        self.assertFalse(result["ok"])
        self.assertIn("解析", result["detail"])

    def test_05_bad_json_is_reported_not_raised(self) -> None:
        result = self._run("我算不出来", {"stem": "题干"})
        self.assertFalse(result["ok"])
        self.assertIn("JSON", result["detail"])

    def test_06_model_answer_and_solution_are_normalized_stem_kept(self) -> None:
        context = {"type": "solution", "stem": r"若 \(m_1 m_2\) 是两根", "answer": "", "options": []}
        result = self._run(wire.dumps({
            "answer": r"\(m_1=1\)", "solution": r"由 \[m_1 m_2=2\] 得证。",
        }, ensure_ascii=False), context)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["question"]["answer"], "$m_{1}=1$")
        self.assertEqual(result["question"]["solution"], r"由 $$m_{1}\,m_{2}=2$$ 得证。")
        self.assertEqual(result["question"]["stem"], context["stem"], "题干必须原样保留")


class PromptTranscriptOnlyTest(unittest.TestCase):
    """自动识别只转录：答案与解析只能照抄原图，手动【解析本题】不受影响。"""

    def test_ocr_prompt_forbids_solving(self) -> None:
        self.assertIn("图里没有", ai_recognize.SYSTEM_PROMPT)
        self.assertIn("绝不自己解题", ai_recognize.SYSTEM_PROMPT)
        for token in ("single_choice", "multiple_choice", "fill_blank", "proof",
                      "拿不准"):
            self.assertIn(token, ai_recognize.SYSTEM_PROMPT)

    def test_solve_prompt_still_answers_for_manual_button(self) -> None:
        self.assertIn("只负责补答案与解析", ai_recognize.SOLVE_SYSTEM_PROMPT)

    def test_local_vlm_prompt_forbids_solving(self) -> None:
        self.assertIn("图里没有", vlm_local.QUESTION_PROMPT)
        self.assertIn("绝不自己解题", vlm_local.QUESTION_PROMPT)

    def test_media_prompt_forbids_self_answering(self) -> None:
        self.assertIn("绝不自行解答", media.OCR_SYSTEM_PROMPT)


if __name__ == "__main__":
    unittest.main()
