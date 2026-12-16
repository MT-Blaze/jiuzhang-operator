"""答案回填质量门禁（2026-12-09）：题干字典修上标、可疑判定、落地闸口。

全用纯函数与假 items：不连云端、不碰真实 ``data/``。
运行：``.venv/Scripts/python.exe -m unittest tests.test_answer_quality``
"""

from __future__ import annotations

try:  # 录题后端已迁入插件：把模块名挂回历史路径供断言复用
    from tests import editor_v2_support  # noqa: F401
except ModuleNotFoundError:  # 直接按脚本路径运行时补一次仓库根
    import sys as _sys, pathlib as _path
    _sys.path.insert(0, str(_path.Path(__file__).resolve().parents[1]))
    from tests import editor_v2_support  # noqa: F401

import unittest

from app.core.ingest.intake import answer_quality
from app.core.ingest.intake import solutions
from app.core.ingest.intake import text as intake_text


class RepairTest(unittest.TestCase):
    """题干字典：只修题干里确实印过的上标与对数底数。"""

    def test_superscripts_and_logs_are_repaired_from_stem(self) -> None:
        document = {"stem": r"$f(x)=\log_{9}(9^{x}+1)+kx$；$g(x)=9^{f(x)}\cdot 3^{x}$"}
        text = "g(x)=9f(x).3x−2m·3*+2，1og9(9x+1)"
        repaired, fixed = answer_quality.repair_text(text, document)
        self.assertIn(r"\log_{9}", repaired)
        self.assertIn(r"9^{f(x)}", repaired)
        self.assertIn(r"3^{x}", repaired)
        self.assertIn(r"9^{x}", repaired)
        self.assertTrue(fixed)

    def test_caretless_math_is_wrapped_for_rendering(self) -> None:
        document = {"stem": r"$9^{x}$"}
        repaired, _fixed = answer_quality.repair_text(r"f(x)=9x+1", document)
        self.assertIn(r"9^{x}", repaired)
        self.assertIn("$f(x)=9^{x}+1$", repaired)


class GateTest(unittest.TestCase):
    """答案/解析分开判：分数碎片、选项、题号、噪声各有一条原因。"""

    def test_split_answer_is_suspicious(self) -> None:
        verdict = answer_quality.check_answer("（1）k =\n2\n(2) 存在 m = √2",
                                              {"type": "solution", "stem": "题干"})
        self.assertFalse(verdict.ok)
        self.assertIn("分数碎片", verdict.reasons)

    def test_choice_answer_outside_options_is_suspicious(self) -> None:
        document = {"type": "single_choice", "stem": "题干",
                    "options": [{"key": key, "content": key.lower()}
                                for key in ("A", "B", "C", "D")]}
        verdict = answer_quality.check_answer("E", document, 3)
        self.assertFalse(verdict.ok)
        self.assertIn("答案对不上选项", verdict.reasons)

    def test_wrong_question_block_head_is_suspicious(self) -> None:
        verdict = answer_quality.check_solution("6. 这是下一题的解析", {"stem": "题干"}, 5)
        self.assertFalse(verdict.ok)
        self.assertTrue(any("解析串题" in reason for reason in verdict.reasons),
                        verdict.reasons)

    def test_noise_symbols_are_suspicious(self) -> None:
        verdict = answer_quality.check_answer(r"\frac{1}{3} ]u[2,+0]", {"stem": "题干"}, 15)
        self.assertFalse(verdict.ok)
        self.assertIn("公式噪声：区间符号错乱", verdict.reasons)

    def test_choice_answer_with_trailing_junk_takes_first_line(self) -> None:
        document = {"type": "single_choice", "stem": "题干",
                    "options": [{"key": key, "content": key} for key in "ABCD"]}
        verdict = answer_quality.check_answer("B\n试资讯", document, 7)
        self.assertTrue(verdict.ok, verdict.reasons)
        self.assertEqual(verdict.text, "B")
        self.assertIn("答案行尾杂质已剔除", verdict.fixed)

    def test_choice_answer_with_second_letter_line_is_not_truncated(self) -> None:
        document = {"type": "multiple_choice", "stem": "题干",
                    "options": [{"key": key, "content": key} for key in "ABCD"]}
        verdict = answer_quality.check_answer("A\nB", document, 10)
        self.assertEqual(verdict.text, "A\nB")
        self.assertNotIn("答案行尾杂质已剔除", verdict.fixed)

    def test_choice_answer_with_letter_outside_options_stays_suspicious(self) -> None:
        document = {"type": "single_choice", "stem": "题干",
                    "options": [{"key": key, "content": key} for key in "ABC"]}
        verdict = answer_quality.check_answer("D\n[(3-a)x]", document, 5)
        self.assertFalse(verdict.ok)
        self.assertIn("答案对不上选项", verdict.reasons)


class MathFormatGateTest(unittest.TestCase):
    """公式格式门禁：坏定界/不配对/纯文本写法一律拒收，规范 LaTeX 放行。"""

    def test_split_dollar_around_or_is_rejected(self) -> None:
        text = r"得 $∁_U B=\{x|2≤x≤3$ 或 $x≥5}。$"
        verdict = answer_quality.check_solution(text, {"stem": "题干"}, 17)
        self.assertFalse(verdict.ok)
        self.assertIn("公式花括号不配对", verdict.reasons)

    def test_unclosed_dollar_is_rejected(self) -> None:
        verdict = answer_quality.check_solution(
            r"所以 $x>1 时取等号。", {"stem": "题干"}, 19)
        self.assertFalse(verdict.ok)
        self.assertIn("公式定界符 $ 不配对", verdict.reasons)

    def test_plain_sqrt_and_slash_fraction_are_rejected(self) -> None:
        sqrt = answer_quality.check_solution(
            r"则 $14-ab=2a+b≥2√(2ab)$", {"stem": "题干"}, 12)
        self.assertFalse(sqrt.ok)
        self.assertIn("公式用了纯文本根号 √", sqrt.reasons)
        slash = answer_quality.check_solution(
            r"则 $a/(a+1)+(b+1)/(b+2)$", {"stem": "题干"}, 12)
        self.assertFalse(slash.ok)
        self.assertIn("公式用了斜杠分式 a/b", slash.reasons)

    def test_unbalanced_left_right_is_rejected(self) -> None:
        verdict = answer_quality.check_solution(
            r"所以 $\left\{x\mid x>1$", {"stem": "题干"}, 5)
        self.assertFalse(verdict.ok)
        self.assertIn("公式 \\left/\\right 不配对", verdict.reasons)

    def test_valid_latex_solution_passes(self) -> None:
        text = (
            r"由已知 $A=\{x|x\geqslant 2\}$，$B=\{x|3\lt x\lt 5\}$，" "\n"
            r"得 $A\cup B=\{x|x\geqslant 2\}$；" "\n"
            r"得 $\complement_{U}B=\left\{x\mid 2\leqslant x\leqslant 3"
            r"\text{或} x\geqslant 5\right\}$。"
        )
        verdict = answer_quality.check_solution(text, {"stem": "题干"}, 17)
        self.assertTrue(verdict.ok, verdict.reasons)

    def test_slash_inside_text_group_is_not_flagged(self) -> None:
        text = r"速度单位是 $\text{m/s}$，所以 $x>0$。"
        verdict = answer_quality.check_solution(text, {"stem": "题干"}, 3)
        self.assertTrue(verdict.ok, verdict.reasons)


class ApplyGateTest(unittest.TestCase):
    """可疑内容不硬填；批量重跑可用通过门禁的新内容替换旧的可疑内容。"""

    def test_suspicious_answer_is_not_written(self) -> None:
        document = {"stem": "题干", "type": "fill_blank"}
        warnings: list[str] = []
        intake_text.apply_entry(document, solutions.AnswerEntry(1, "3\n3"), warnings)
        self.assertNotIn("answer", document)
        self.assertTrue(any("答案可疑" in note for note in warnings), warnings)

    def test_replace_suspicious_old_answer_when_new_one_passes(self) -> None:
        document = {
            "stem": r"$k$ 的值", "type": "solution",
            "source": {"question_no": "20"},
            "answer": {"kind": "text", "content": "(1) k =\n2", "final": "(1) k =\n2"},
        }
        warnings: list[str] = []
        gate = intake_text.apply_entry(
            document,
            solutions.AnswerEntry(20, r"(1) k =\frac{1}{2}",
                                  kind="solution", from_section=True),
            warnings, replace_suspicious=True)
        self.assertTrue(gate["answer"].ok)
        self.assertIn(r"\frac{1}{2}", document["answer"]["final"])
        self.assertTrue(any("替换" in note for note in warnings), warnings)

    def test_existing_good_answer_is_still_kept(self) -> None:
        document = {"stem": "题干", "type": "fill_blank",
                    "answer": {"kind": "text", "content": "2", "final": "2"}}
        warnings: list[str] = []
        intake_text.apply_entry(document, solutions.AnswerEntry(1, "3"), warnings,
                                replace_suspicious=True)
        self.assertEqual(document["answer"]["final"], "2")
        self.assertTrue(any("不一致" in note for note in warnings), warnings)

    def test_both_suspicious_answers_clear_the_old_value(self) -> None:
        document = {"stem": "题干", "type": "fill_blank",
                    "extensions": {"org.jiuzhang.editor": {
                        "answer_from": "original"}},
                    "answer": {"kind": "text", "content": "3\n3", "final": "3\n3"}}
        warnings: list[str] = []
        intake_text.apply_entry(document, solutions.AnswerEntry(1, "1\n3\n3"),
                                warnings, replace_suspicious=True)
        self.assertNotIn("answer", document)
        self.assertNotIn("answer_from",
                         document["extensions"]["org.jiuzhang.editor"])
        self.assertTrue(any("已清空" in note for note in warnings), warnings)

    def test_suspicious_old_answer_is_kept_when_answer_page_has_none(self) -> None:
        document = {"stem": "题干", "type": "fill_blank",
                    "answer": {"kind": "text", "content": "3\n3", "final": "3\n3"}}
        warnings: list[str] = []
        intake_text.apply_entry(document, solutions.AnswerEntry(1, ""), warnings,
                                replace_suspicious=True)
        self.assertEqual(document["answer"]["final"], "3\n3")


if __name__ == "__main__":
    unittest.main()
