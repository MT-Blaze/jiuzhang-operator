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

# 表格样本：两行两列，单元格里带行内公式；HTML 与 Markdown 两种模型写法各一份。
TABLE_HTML = ("<table><tr><td>分组</td><td>频数 $f_i$</td></tr>"
              "<tr><td>$[0,10)$</td><td>12</td></tr></table>")
TABLE_MARKDOWN = ("| 分组 | 频数 $f_i$ |\n"
                  "| :--- | ---: |\n"
                  "| $[0,10)$ | 12 |")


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
        self.assertIn("\\begin{answer}\nB\n\\end{answer}", source)
        self.assertIn("\\begin{analysis}\n代入即可\n\\end{analysis}", source)

    def test_multi_adds_marker_and_duplicate_bracket_is_merged(self) -> None:
        source = build_exam_source({
            "type": "multiple_choice", "stem": "下列正确的是（  ）（ ）", "answer": "AB",
            "options": [{"key": "A", "content": "a"}, {"key": "B", "content": "b"}],
        })
        self.assertNotIn("（多选）", source)
        self.assertEqual(source.count("\\paren"), 1)

    def test_solution_uses_problem_env(self) -> None:
        source = build_exam_source({"type": "solution", "stem": "求证 $a=b$", "answer": "略"})
        self.assertTrue(source.startswith("\\begin{problem}"))
        self.assertIn("\\begin{answer}\n略\n\\end{answer}", source)

    def test_delimiters_are_normalized_before_wrapping(self) -> None:
        """模型给的 \\(...\\) / \\[...\\] 不许原样落进源码，必须归一成 $ / $$。"""
        source = build_exam_source({
            "type": "solution",
            "stem": r"求 \[x=1\] 的值",
            "answer": r"\(2\)",
            "solution": r"代入 \(x=1\) 得 \(y=2\)。",
        })
        self.assertIn("$$x=1$$", source)
        self.assertIn("\\begin{answer}\n$2$\n\\end{answer}", source)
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
        self.assertIn("\\begin{answer}\nB\n\\end{answer}", result["source"])
        self.assertFalse(result["mock"])

    def test_02_missing_assignment_is_structured_failure(self) -> None:
        empty = ai_center.TaskBinding("ocr", "", "", "", "", "")
        result = self._run("{}", binding=empty)
        self.assertFalse(result["ok"])
        self.assertIn("API 配置", result["detail"])

    def test_02b_no_max_tokens_and_reasoning_effort_forwarded(self) -> None:
        calls: list[dict] = []

        async def fake(_self, **kwargs):
            calls.append(kwargs)
            return {"content": wire.dumps(
                {"type": "solution", "stem": "题干", "answer": "", "solution": ""},
                ensure_ascii=False), "mock": False, "model": "qwen-vl-max"}

        binding = ai_center.TaskBinding(
            task="ocr", account_id="acc_0000000000", name="阿里",
            base_url="https://ygxnhzy.cn/v1", api_key="fixture-key",
            model="DeepSeek-V4.1-Flash", reasoning_effort="max")
        with mock.patch.object(ai_center, "resolve_task", return_value=binding), \
                mock.patch.object(ai_recognize.OpenAICompatibleProvider, "chat_completion", fake):
            asyncio.run(ai_recognize.recognize([IMAGE], {}, "ocr"))
        self.assertNotIn("max_tokens", calls[0])
        self.assertEqual(calls[0]["reasoning_effort"], "max")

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

    def test_12_html_tables_become_tabular_in_every_field(self) -> None:
        """模型按要求吐 HTML 表格：返回给编辑器的题干/选项/解析必须已是 tabular。"""
        document = {
            "type": "single_choice",
            "stem": "统计如下表：\n" + TABLE_HTML + "\n求平均数。",
            "options": [{"key": "A", "content": TABLE_HTML}, {"key": "B", "content": "$2$"}],
            "answer": "B",
            "solution": "由下表\n" + TABLE_HTML + "\n得 $12$。",
            "question_no": "3",
            "difficulty": "L2",
        }
        result = self._run(wire.dumps(document, ensure_ascii=False))
        self.assertTrue(result["ok"], result)
        question = result["question"]
        fields = [question["stem"], question["options"][0]["content"],
                  question["solution"]]
        for field in fields:
            self.assertNotIn("<table", field)
            self.assertTrue(field.count(r"\begin{tabular}") >= 1, field)
            self.assertIn(r"\end{tabular}", field)
        self.assertIn("分组 & 频数", question["stem"])
        self.assertIn("$[0,10)$ & 12", question["solution"])
        self.assertIn(r"\begin{tabular}", result["source"])

    def test_13_markdown_tables_are_converted_before_line_merge(self) -> None:
        """Markdown 竖线表在折行清洗前就必须换成 tabular，否则被并成一行就认不出。"""
        document = {
            "type": "solution",
            "stem": "统计如下：\n" + TABLE_MARKDOWN + "\n求平均数。",
            "answer": "12",
            "solution": "见下表\n" + TABLE_MARKDOWN + "\n得 $12$。",
        }
        result = self._run(wire.dumps(document, ensure_ascii=False))
        self.assertTrue(result["ok"], result)
        question = result["question"]
        for field in (question["stem"], question["solution"]):
            self.assertNotIn("| ---", field)
            self.assertIn(r"\begin{tabular}", field)
        self.assertIn("分组 & 频数 $f_{i}$", question["stem"])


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

    def _run_sequence(self, outputs, context=None, binding=SOLVE_BINDING):
        """按次序回多条模型响应，顺便把每次调用的 kwargs 记下来。"""
        sequence = list(outputs)
        calls: list[dict] = []

        async def fake(_self, **kwargs):
            calls.append(kwargs)
            return dict(sequence[min(len(calls) - 1, len(sequence) - 1)])

        with mock.patch.object(ai_center, "resolve_task", return_value=binding), \
                mock.patch.object(ai_recognize.OpenAICompatibleProvider, "chat_completion", fake):
            result = asyncio.run(ai_recognize.recognize([], context or {}, "solve"))
        return result, calls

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
        self.assertIn("\\begin{answer}\nB\n\\end{answer}", result["source"])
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
        self.assertEqual(result["code"], "no_answer")
        self.assertIn("答案", result["detail"])

    def test_06_model_answer_and_solution_are_normalized_stem_kept(self) -> None:
        context = {"type": "solution", "stem": r"若 \(m_1 m_2\) 是两根", "answer": "", "options": []}
        result = self._run(wire.dumps({
            "answer": r"\(m_1=1\)", "solution": r"由 \[m_1 m_2=2\] 得证。",
        }, ensure_ascii=False), context)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["question"]["answer"], "$m_{1}=1$")
        self.assertEqual(result["question"]["solution"], r"由 $$m_{1}\,m_{2}=2$$ 得证。")
        self.assertEqual(result["question"]["stem"], context["stem"], "题干必须原样保留")

    def test_07_answer_is_lifted_from_the_solution_tail(self) -> None:
        """新提示词只吐解析 + 末尾答案行：answer 与 solution 必须同源。"""
        context = {
            "type": "single_choice",
            "stem": "函数 $f(x)=x^2$ 的导数是（  ）",
            "options": [{"key": "A", "content": "$x$"}, {"key": "B", "content": "$2x$"}],
        }
        result = self._run("由幂函数求导公式得 $f'(x)=2x$，故选 B。\n\n答案：B", context)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["question"]["answer"], "B")
        self.assertEqual(result["answer_source"], "solution")
        self.assertNotIn("答案：", result["question"]["solution"], "答案行必须从解析正文里剥掉")
        self.assertIn("\\begin{answer}\nB\n\\end{answer}", result["source"])

    def test_08_json_answer_field_is_only_a_fallback(self) -> None:
        context = {"type": "solution", "stem": "求证 $a=b$。", "options": []}
        result = self._run(wire.dumps({
            "answer": "$a=b$", "solution": "由条件推出。", "note": "旧契约",
        }, ensure_ascii=False), context)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["answer_source"], "fallback")
        self.assertEqual(result["question"]["answer"], "$a=b$")
        self.assertEqual(result["question"]["solution"], "由条件推出。")
        self.assertEqual(result["note"], "旧契约")

    def test_09_truncated_output_retries_with_a_shorter_ask(self) -> None:
        context = {"type": "solution", "stem": "求证 $a=b$。", "options": []}
        result, calls = self._run_sequence([
            {"content": "很长的解析", "finish_reason": "length",
             "usage": {"prompt_tokens": 100, "completion_tokens": 800}},
            {"content": "缩短后的解析。\n答案：$a=b$", "finish_reason": "stop",
             "usage": {"prompt_tokens": 120, "completion_tokens": 90}},
        ], context)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["attempts"], 2)
        self.assertEqual(result["finish_reason"], "stop")
        self.assertEqual(result["usage"], {"prompt_tokens": 220, "completion_tokens": 890})
        self.assertIsNone(calls[0].get("max_tokens"), "单题解析不再硬编码 max_tokens")
        self.assertIsNone(calls[1].get("max_tokens"))
        self.assertIn("这次只输出一个 JSON 对象：solution 省略到 300 字以内",
                      calls[1]["user_message"])
        self.assertNotIn("上一轮输出被截断", calls[0]["user_message"])

    def test_10_truncated_twice_fails_loudly_instead_of_saving_half(self) -> None:
        context = {"type": "solution", "stem": "求证 $a=b$。", "options": []}
        result, calls = self._run_sequence([
            {"content": "半截", "finish_reason": "length"},
            {"content": "还是半截", "finish_reason": "length"},
        ], context)
        self.assertEqual(len(calls), 2)
        self.assertFalse(result["ok"])
        self.assertEqual(result["code"], "truncated")
        self.assertEqual(result["finish_reason"], "length")
        self.assertNotIn("question", result, "截断不许静默返回空题")

    def test_11_two_letters_promote_single_choice_to_multiple(self) -> None:
        context = {
            "type": "single_choice",
            "stem": "下列结论正确的是\\paren",
            "options": [{"key": key, "content": key} for key in "ABCD"],
        }
        result = self._run("A、C 都成立。\n答案：AC", context)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["question"]["type"], "multiple_choice")
        self.assertEqual(result["type_source"], "answer_letters")
        self.assertTrue(result["type_conflict"])
        self.assertEqual(result["question"]["answer"], "AC")
        self.assertNotIn("（多选）", result["source"])

    def test_12_title_beats_answer_letter_count(self) -> None:
        """判据一优先：标题写「多选」，答案只有 1 个字母也按多选，并记冲突。"""
        context = {
            "type": "single_choice",
            "stem": "（多选）下列结论正确的是\\paren",
            "options": [{"key": key, "content": key} for key in "ABCD"],
        }
        result = self._run("只有 A 成立。\n答案：A", context)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["question"]["type"], "multiple_choice")
        self.assertEqual(result["type_source"], "title")
        self.assertTrue(result["type_conflict"])

    def test_13_fill_blank_answer_letters_do_not_change_type(self) -> None:
        context = {"type": "fill_blank", "stem": "集合 $A\\cup B$ 是 \\fillin.", "options": []}
        result = self._run("并集为 $\\{a,b\\}$。\n答案：$\\{a,b\\}$", context)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["question"]["type"], "fill_blank")
        self.assertEqual(result["type_source"], "context")

    def test_14_solution_table_becomes_tabular(self) -> None:
        """【解析本题】解析里出表格：同样必须落地成 tabular，题干一字不改。"""
        context = {"type": "solution", "stem": "某班成绩统计如下 $\\fillin$。", "options": []}
        result = self._run(wire.dumps({
            "answer": "12",
            "solution": "整理数据得下表：\n" + TABLE_HTML + "\n故平均数为 $12$。",
        }, ensure_ascii=False), context)
        self.assertTrue(result["ok"], result)
        solution = result["question"]["solution"]
        self.assertNotIn("<table", solution)
        self.assertIn(r"\begin{tabular}", solution)
        self.assertIn(r"\end{tabular}", solution)
        self.assertIn("分组 & 频数", solution)
        self.assertEqual(result["question"]["stem"], context["stem"], "题干必须原样保留")
        self.assertIn(r"\begin{tabular}", result["source"])


class SolutionOcrTest(unittest.TestCase):
    """【截图解析】：solution_ocr 走「视觉识别(OCR)」绑定，只转写答案/解析。"""

    BINDING_OCR = ai_center.TaskBinding(
        task="ocr", account_id="acc_0000000000", name="阿里",
        base_url="https://gateway.test/v1", api_key="fixture-key",
        model="qwen-vl-max", reasoning_effort="high",
    )

    def _run(self, content, images=None, context=None,
             binding=None):
        calls: list[dict] = []

        async def fake(_self, **kwargs):
            calls.append(kwargs)
            return {"content": content, "mock": False, "model": "qwen-vl-max",
                    "usage": {"prompt_tokens": 11, "completion_tokens": 7},
                    "finish_reason": "stop"}

        binding = binding or self.BINDING_OCR
        with mock.patch.object(ai_center, "resolve_task",
                               return_value=binding) as resolve, \
                mock.patch.object(ai_recognize.OpenAICompatibleProvider,
                                  "chat_completion", fake):
            result = asyncio.run(ai_recognize.recognize(
                images if images is not None else [IMAGE],
                context if context is not None else {"stem": "已知 $x+1=2$"},
                "solution_ocr"))
        return result, calls, resolve

    def test_01_fenced_json_answer_empty_and_reasoning_effort(self) -> None:
        content = ('```json\n'
                   '{"answer": "", "solution": "由 $x+1=2$ 得 $x=1$。\\n第二行"}'
                   '\n```')
        result, calls, resolve = self._run(content)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["answer"], "")
        self.assertIn("由 $x+1=2$ 得 $x=1$。\n第二行", result["solution"])
        self.assertEqual(result["model"], "qwen-vl-max")
        self.assertEqual(result["usage"],
                         {"prompt_tokens": 11, "completion_tokens": 7})
        self.assertEqual(result["finish_reason"], "stop")
        resolve.assert_called_once_with("ocr")
        self.assertNotIn("max_tokens", calls[0], "截图解析同样不设 max_tokens 上限")
        self.assertEqual(calls[0]["reasoning_effort"], "high")
        self.assertEqual(calls[0]["task"], "ocr")
        self.assertTrue(calls[0]["images"][0].startswith("data:image/png;base64,"))
        prompt = calls[0]["system_prompt"]
        for token in ("只转写", '"answer"', '"solution"', "绝不计算", "Markdown", "LaTeX"):
            self.assertIn(token, prompt)

    def test_02_answer_present_prose_and_latex_delimiters_normalized(self) -> None:
        content = ('转写结果如下：\n'
                   '{"answer": "B", "solution": "由 \\\\(x=1\\\\) 得 \\\\[y=2\\\\]", "note": "仅转写"}')
        result, calls, _resolve = self._run(
            content, context={"stem": "题干", "question_no": "7",
                              "answer": "旧答案", "solution": "旧解析"})
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["answer"], "B")
        self.assertIn("$x=1$", result["solution"])
        self.assertIn("$$y=2$$", result["solution"])
        self.assertEqual(result["note"], "仅转写")
        message = calls[0]["user_message"]
        self.assertIn("7", message)
        self.assertNotIn("旧答案", message, "旧答案不进截图解析提示词，避免先入为主")
        self.assertNotIn("旧解析", message)

    def test_03_malformed_json_is_structured_failure(self) -> None:
        result, calls, _resolve = self._run("抱歉，我看不清这张图")
        self.assertFalse(result["ok"])
        self.assertIn("JSON", result["detail"])
        self.assertEqual(len(calls), 1, "截图解析不进入题型/知识点重试循环")
        self.assertEqual(result["model"], "qwen-vl-max")

    def test_04_both_fields_empty_is_structured_failure(self) -> None:
        result, _calls, _resolve = self._run('{"answer": "", "solution": ""}')
        self.assertFalse(result["ok"])
        self.assertIn("没认出", result["detail"])

    def test_05_no_image_or_missing_binding_is_rejected_before_network(self) -> None:
        result, calls, _resolve = self._run('{"answer": "A", "solution": "略"}', images=[])
        self.assertFalse(result["ok"])
        self.assertIn("截图", result["detail"])
        self.assertEqual(calls, [])
        empty = ai_center.TaskBinding("ocr", "", "", "", "", "")
        result, calls, _resolve = self._run("{}", binding=empty)
        self.assertFalse(result["ok"])
        self.assertIn("API 配置", result["detail"])
        self.assertEqual(calls, [])

    def test_06_images_are_capped_at_three(self) -> None:
        images = [
            "data:image/png;base64," + base64.b64encode(
                b"\x89PNG\r\n\x1a\nfake%d" % index).decode("ascii")
            for index in range(5)
        ]
        result, calls, _resolve = self._run(
            '{"answer": "", "solution": "正文"}', images=images)
        self.assertTrue(result["ok"], result)
        self.assertEqual(len(calls[0]["images"]), 3)


class ProviderFinishReasonTest(unittest.TestCase):
    """Provider 必须把服务端的 finish_reason 原样带回：截断只能靠它认。"""

    def test_finish_reason_usage_and_max_tokens_are_passed_through(self) -> None:
        from app.core.ai.platform import client as ai_client

        captured = {}

        class FakeResponse:
            status = 200

            def read(self) -> bytes:
                return wire.dumps({
                    "model": "m",
                    "choices": [{"message": {"content": "x"}, "finish_reason": "length"}],
                    "usage": {"prompt_tokens": 3, "completion_tokens": 9},
                }).encode("utf-8")

            def __enter__(self):
                return self

            def __exit__(self, *_exc) -> bool:
                return False

        def fake_urlopen(request, timeout=0):
            captured["body"] = wire.loads(request.data.decode("utf-8"))
            return FakeResponse()

        provider = ai_client.OpenAICompatibleProvider(
            api_key="fixture-key", base_url="https://gateway.test/v1", default_model="m")
        with mock.patch.object(ai_client.urllib.request, "urlopen", side_effect=fake_urlopen):
            result = asyncio.run(provider.chat_completion("s", "u", max_tokens=8000))
        self.assertEqual(result["finish_reason"], "length")
        self.assertEqual(result["usage"], {"prompt_tokens": 3, "completion_tokens": 9})
        self.assertEqual(captured["body"]["max_tokens"], 8000)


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

    def test_solve_prompt_asks_for_json_and_a_final_answer_line(self) -> None:
        prompt = ai_recognize.SOLVE_SYSTEM_PROMPT
        for token in ("只输出一个 JSON 对象", "只负责补答案与解析", "figures",
                      "单独一行", "答案：<答案>", "多选写连续字母如 AD"):
            self.assertIn(token, prompt)

    def test_local_vlm_prompt_forbids_solving(self) -> None:
        self.assertIn("图里没有", vlm_local.QUESTION_PROMPT)
        self.assertIn("绝不自己解题", vlm_local.QUESTION_PROMPT)

    def test_media_prompt_forbids_self_answering(self) -> None:
        self.assertIn("绝不自行解答", media.OCR_SYSTEM_PROMPT)

    def test_recognize_prompt_pins_the_table_contract(self) -> None:
        prompt = ai_recognize.SYSTEM_PROMPT
        for token in ("表格写法", "<table><tr><td>", "不要用 Markdown 竖线表",
                      r"不要写 \begin{tabular}", "每行单元格个数保持一致",
                      "合并单元格", "$...$"):
            self.assertIn(token, prompt)

    def test_solve_prompt_pins_the_table_contract_for_solution_only(self) -> None:
        prompt = ai_recognize.SOLVE_SYSTEM_PROMPT
        self.assertIn("表格写法（只针对 solution）", prompt)
        self.assertIn("<table><tr><td>", prompt)
        self.assertIn("不要用 Markdown 竖线表", prompt)


if __name__ == "__main__":
    unittest.main()
