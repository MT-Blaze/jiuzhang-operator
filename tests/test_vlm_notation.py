# -*- coding: utf-8 -*-
"""本地 VLM 记号归一（#MINICPM-NOTATION）：纯函数＋接线，fake 传输层不起真服务。

覆盖：围栏已闭/未闭/无围栏/语言标签残留／\\( \\) 与 \\[ \\]／裸数学 run 包裹／
已定界不重包／纯数字·中文·选项字母·URL·日期·英文句不动／options 与 solution／
answer 不包／开关回退／recognize_image 两通道接线。
运行：``.venv/Scripts/python.exe -m unittest tests.test_vlm_notation``
"""

from __future__ import annotations

try:  # 录题后端已迁入插件：把模块名挂回历史路径供断言复用
    from tests import editor_v2_support  # noqa: F401
except ModuleNotFoundError:  # 直接按脚本路径运行时补一次仓库根
    import sys as _sys, pathlib as _path
    _sys.path.insert(0, str(_path.Path(__file__).resolve().parents[1]))
    from tests import editor_v2_support  # noqa: F401

import re
import unittest
from unittest import mock

from app.core.content import vlm_notation
from app.core.ingest.recognize import vlm_local

ENDPOINT = {"base_url": "http://127.0.0.1:43210", "token": "tok"}


class StripFencesTest(unittest.TestCase):
    def test_closed_fence_with_language_tag(self) -> None:
        self.assertEqual(vlm_notation.strip_fences("```latex\nx = 1\n```").strip(),
                         "x = 1")

    def test_closed_fence_without_language_tag(self) -> None:
        self.assertEqual(vlm_notation.strip_fences("```\nx^2\n```").strip(), "x^2")

    def test_inline_fence_same_line(self) -> None:
        self.assertEqual(vlm_notation.strip_fences("```x = 1```"), "x = 1")

    def test_unclosed_opening_fence_keeps_body(self) -> None:
        self.assertEqual(vlm_notation.strip_fences("```latex\nx = 1").strip(), "x = 1")

    def test_no_fence_is_verbatim(self) -> None:
        self.assertEqual(vlm_notation.strip_fences("求 x=1"), "求 x=1")

    def test_language_tag_does_not_leak(self) -> None:
        out = vlm_notation.strip_fences("```latex\nx = 1\n```")
        self.assertNotIn("latex", out)
        self.assertNotIn("```", out)


class UnwrapDelimitersTest(unittest.TestCase):
    def test_inline_parens_become_dollars(self) -> None:
        self.assertEqual(vlm_notation.unwrap_delimiters(r"\(x+1\)"), "$x+1$")

    def test_display_brackets_become_double_dollars(self) -> None:
        self.assertEqual(vlm_notation.unwrap_delimiters(r"\[x^2\]"), "$$x^2$$")

    def test_mixed_sentence(self) -> None:
        self.assertEqual(vlm_notation.unwrap_delimiters(r"由 \(a\) 得 \[b\]"),
                         "由 $a$ 得 $$b$$")

    def test_escaped_backslash_is_left_alone(self) -> None:
        self.assertEqual(vlm_notation.unwrap_delimiters(r"\\(x\\)"), r"\\(x\\)")

    def test_existing_dollars_are_not_rewritten(self) -> None:
        self.assertEqual(vlm_notation.unwrap_delimiters("$x$ 与 $$y$$"), "$x$ 与 $$y$$")


class WrapBareMathTest(unittest.TestCase):
    def test_bare_equation_is_wrapped(self) -> None:
        self.assertEqual(vlm_notation.wrap_bare_math("求 x=1 的解"),
                         "求 $x=1$ 的解")

    def test_face_sample_stem(self) -> None:
        text = "已知 f(x)=x^2+1，求 f(1)="
        self.assertEqual(vlm_notation.wrap_bare_math(text),
                         "已知 $f(x)=x^2+1$，求 $f(1)=$")

    def test_face_sample_inequality(self) -> None:
        text = "若 a>b>0，则 a^2>b^2"
        self.assertEqual(vlm_notation.wrap_bare_math(text),
                         "若 $a>b>0$，则 $a^2>b^2$")

    def test_bare_latex_command_run_is_wrapped_once(self) -> None:
        text = r"计算 \frac{3}{4}+\frac{1}{4} 的值"
        self.assertEqual(vlm_notation.wrap_bare_math(text),
                         r"计算 $\frac{3}{4}+\frac{1}{4}$ 的值")

    def test_existing_inline_math_is_not_rewrapped(self) -> None:
        text = "由 $x=1$ 且 $y=2$"
        self.assertEqual(vlm_notation.wrap_bare_math(text), text)

    def test_existing_display_math_is_not_rewrapped(self) -> None:
        text = "$$x^2+1$$"
        self.assertEqual(vlm_notation.wrap_bare_math(text), text)

    def test_pure_digits_and_chinese_are_left_alone(self) -> None:
        for text in ("共有 12 个", "单调递增", "-1", "2026-11-21", "10:30"):
            with self.subTest(text=text):
                self.assertEqual(vlm_notation.wrap_bare_math(text), text)

    def test_option_letters_and_enumeration_are_left_alone(self) -> None:
        for text in ("A", "AB", "A、B、C", "A. B. C.", "1. 2. 3."):
            with self.subTest(text=text):
                self.assertEqual(vlm_notation.wrap_bare_math(text), text)

    def test_url_is_left_alone(self) -> None:
        text = "详见 https://example.com/a=1 下载"
        self.assertEqual(vlm_notation.wrap_bare_math(text), text)

    def test_markdown_bold_marker_is_left_alone(self) -> None:
        self.assertEqual(vlm_notation.wrap_bare_math("**解析**"), "**解析**")

    def test_escaped_dollar_is_left_alone(self) -> None:
        self.assertEqual(vlm_notation.wrap_bare_math(r"价格 \$5"), r"价格 \$5")

    def test_english_sentence_is_left_alone(self) -> None:
        text = "The answer is x=1"
        self.assertEqual(vlm_notation.wrap_bare_math(text), text)

    def test_inline_code_is_left_alone(self) -> None:
        self.assertEqual(vlm_notation.wrap_bare_math("`x=1`"), "`x=1`")

    def test_broken_latex_command_is_not_wrapped(self) -> None:
        text = r"\text{甲"
        self.assertEqual(vlm_notation.wrap_bare_math(text), text)

    def test_each_line_is_processed_separately(self) -> None:
        self.assertEqual(vlm_notation.wrap_bare_math("求 x=1\n则 y=2"),
                         "求 $x=1$\n则 $y=2$")

    def test_parallel_point_list_splits_top_level_commas(self) -> None:
        self.assertEqual(vlm_notation.wrap_bare_math("A, C, C_1, A_1"),
                         "$A$，$C$，$C_1$，$A_1$")
        self.assertEqual(vlm_notation.wrap_bare_math("C_1, M, O"),
                         "$C_1$，$M$，$O$")

    def test_bare_coordinates_are_wrapped_whole(self) -> None:
        for text in ("(1,2)", "(-1,3/2)", "(0,0)"):
            self.assertEqual(vlm_notation.wrap_bare_math(text), "$" + text + "$")
        self.assertEqual(vlm_notation.wrap_bare_math("点(1,2)处"),
                         "点$(1,2)$处")
        self.assertEqual(vlm_notation.wrap_bare_math("点（1，2）处"),
                         "点$(1,2)$处")
        self.assertEqual(vlm_notation.wrap_bare_math("(1，2)"), "$(1,2)$")

    def test_sentence_punctuation_stays_outside_math(self) -> None:
        """公式收尾的句读留在公式外并用全角；坐标内逗号保持半角。"""
        self.assertEqual(vlm_notation.wrap_bare_math("已知 x=1."),
                         "已知 $x=1$。")
        self.assertEqual(vlm_notation.wrap_bare_math("已知 x=1, 求 y=2"),
                         "已知 $x=1$， 求 $y=2$")
        result = vlm_notation.wrap_bare_math("点（1，2），求 f(x,y)。")
        self.assertIn("$(1,2)$，", result)
        for span in re.findall(r"\$[^$]*\$", result):
            self.assertNotIn("，", span)
            self.assertNotIn("。", span)


class NormalizeQuestionTest(unittest.TestCase):
    def test_stem_solution_and_options_are_normalized(self) -> None:
        question = {
            "stem": "求 x=1 的解",
            "options": [{"key": "A", "content": "x>0"}],
            "solution": "由 x=1 得 x^2=1",
            "answer": "A",
        }
        out = vlm_notation.normalize_question(question)
        self.assertEqual(out["stem"], "求 $x=1$ 的解")
        self.assertEqual(out["options"][0]["content"], "$x>0$")
        self.assertEqual(out["solution"], "由 $x=1$ 得 $x^2=1$")

    def test_answer_is_never_wrapped(self) -> None:
        out = vlm_notation.normalize_question({"stem": "题", "answer": "x=1"})
        self.assertEqual(out["answer"], "x=1")

    def test_input_is_not_mutated(self) -> None:
        question = {"stem": "求 x=1", "options": [{"key": "A", "content": "x>0"}]}
        vlm_notation.normalize_question(question)
        self.assertEqual(question["stem"], "求 x=1")
        self.assertEqual(question["options"][0]["content"], "x>0")

    def test_missing_or_odd_fields_are_tolerated(self) -> None:
        self.assertEqual(vlm_notation.normalize_question({}), {})
        self.assertIsNone(vlm_notation.normalize_question(None))
        out = vlm_notation.normalize_question({"stem": "x=1", "options": "bad"})
        self.assertEqual(out["options"], "bad")


class NormalizeFormulaTest(unittest.TestCase):
    def test_fence_is_stripped(self) -> None:
        self.assertEqual(vlm_notation.normalize_formula("```latex\nx = 1\n```"), "x = 1")

    def test_outer_dollars_are_stripped(self) -> None:
        self.assertEqual(vlm_notation.normalize_formula(" $$x^2$$ "), "x^2")
        self.assertEqual(vlm_notation.normalize_formula("$x$"), "x")

    def test_delimiters_become_bare_latex(self) -> None:
        self.assertEqual(vlm_notation.normalize_formula(r"\(x+1\)"), "x+1")

    def test_fence_and_dollars_together(self) -> None:
        self.assertEqual(
            vlm_notation.normalize_formula("```latex\n$$\\frac{1}{2}$$\n```"),
            "\\frac{1}{2}")

    def test_empty_is_empty(self) -> None:
        self.assertEqual(vlm_notation.normalize_formula(""), "")
        self.assertEqual(vlm_notation.normalize_formula(None), "")


class SwitchFallbackTest(unittest.TestCase):
    def test_switch_off_returns_verbatim(self) -> None:
        with mock.patch.object(vlm_notation, "ENABLE_VLM_NOTATION", False):
            self.assertEqual(vlm_notation.wrap_bare_math("求 x=1"), "求 x=1")
            question = {"stem": "求 x=1", "answer": "x=1"}
            self.assertIs(vlm_notation.normalize_question(question), question)
            self.assertEqual(vlm_notation.normalize_formula("```latex\nx = 1\n```"),
                             "```latex\nx = 1\n```")

    def test_switch_off_formula_keeps_legacy_dollar_strip(self) -> None:
        with mock.patch.object(vlm_notation, "ENABLE_VLM_NOTATION", False):
            self.assertEqual(vlm_notation.normalize_formula(" $$x^2$$ "), "x^2")


class WiringTest(unittest.TestCase):
    def test_question_channel_wraps_bare_math(self) -> None:
        text = ('{"type":"solution","stem":"已知 f(x)=x^2+1，求 f(1)=",'
                '"options":[],"answer":"1","solution":"代入得 f(1)=2"}')
        with mock.patch.object(vlm_local, "_chat",
                               return_value={"ok": True, "text": text}):
            outcome = vlm_local.recognize_image(b"png", ENDPOINT)
        self.assertTrue(outcome["ok"])
        self.assertEqual(outcome["question"]["stem"],
                         "已知 $f(x)=x^2+1$，求 $f(1)=$")
        self.assertEqual(outcome["question"]["solution"], "代入得 $f(1)=2$")
        self.assertEqual(outcome["question"]["answer"], "1")

    def test_question_stem_inside_fence_loses_language_tag(self) -> None:
        text = ('```json\n{"type":"solution","stem":"```latex\\nx = 1\\n```",'
                '"options":[]}\n```')
        with mock.patch.object(vlm_local, "_chat",
                               return_value={"ok": True, "text": text}):
            outcome = vlm_local.recognize_image(b"png", ENDPOINT)
        self.assertTrue(outcome["ok"])
        self.assertEqual(outcome["question"]["stem"], "$x = 1$")

    def test_formula_channel_strips_intern_fence(self) -> None:
        with mock.patch.object(vlm_local, "_chat",
                               return_value={"ok": True,
                                             "text": "```latex\nx = 1\n```"}):
            outcome = vlm_local.recognize_image(b"png", ENDPOINT, kind="formula")
        self.assertTrue(outcome["ok"])
        self.assertEqual(outcome["latex"], "x = 1")

    def test_switch_off_restores_legacy_channel(self) -> None:
        with mock.patch.object(vlm_notation, "ENABLE_VLM_NOTATION", False), \
                mock.patch.object(vlm_local, "_chat",
                                  return_value={"ok": True,
                                                "text": "```latex\nx = 1\n```"}):
            outcome = vlm_local.recognize_image(b"png", ENDPOINT, kind="formula")
        self.assertEqual(outcome["latex"], "```latex\nx = 1\n```")


if __name__ == "__main__":
    unittest.main()
