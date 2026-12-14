"""空位识别单源：``blank_slots`` 的行为锁（军令 #52 收口）。

钉五件事：

1. **认全**——``\\fillin(*)?([...])?``、``\\blank``、``\\underline{...}``
   （``\\quad``/``\\qquad``/``\\hspace{}``/``\\phantom{}``/``~``/``\\text{ }``）、
   ``（ ）``、``( )``、``\\left(\\right)``、``__``、``＿＿``、``\\_\\_\\_\\_``、裸 ``_``；
2. **不误伤**——下标 ``$z _ { 1 }$``、``$R_+$``、``$R_{+}$``、``a_b``、受保护命令组
   （``\\label``/``\\text`` 等）里的下划线不算空；
3. **只出裸 ``\\fillin``**——数学段整段只有一个空位时剥掉 ``$``；空位嵌在公式中间时
   按空位拆数学段，绝不产出 ``$\\fillin$``；
4. **参数消费有交代**——``\\fillin*`` 与 ``\\fillin[提示]`` 归一为裸命令并回 warning；
5. **同源**——``question_parser.count_blanks``、``clean_answer_slot`` 与
   ``blank_slots.rewrite`` 数的是同一批空，改写后 ``\\fillin`` 个数等于空数。

运行：``.venv/Scripts/python.exe -m unittest tests.test_blank_slots``
"""

from __future__ import annotations

import unittest

from app.core.content import blank_slots, latex_style_dict, question_parser, question_text

SLOT = blank_slots.SLOT_KINDS


def rewrite(text: str) -> str:
    return blank_slots.rewrite(text, SLOT)[0]


def math_innards(text: str) -> list[str]:
    """每个数学段的内部文本（去掉 ``$`` / ``$$`` 定界符）。"""
    pieces: list[str] = []
    for start, end, unclosed in latex_style_dict.math_spans(text):
        delim = "$$" if text.startswith("$$", start) else "$"
        inner_end = end if unclosed else end - len(delim)
        pieces.append(text[start + len(delim):inner_end])
    return pieces


class RecognitionTableTest(unittest.TestCase):
    CASES = [
        (r"\fillin", 1),
        (r"\fillin*", 1),
        (r"\fillin[提示]", 1),
        (r"\fillin{}", 1),
        (r"\fillin * [提示] {}", 1),
        (r"\blank", 1),
        (r"\blank{}", 1),
        (r"\underline{\quad}", 1),
        (r"\underline{\qquad}", 1),
        (r"\underline{\hspace{2em}}", 1),
        (r"\underline{\phantom{xx}}", 1),
        (r"\underline{~}", 1),
        (r"\underline{\text{ }}", 1),
        (r"\underline{ }", 1),
        (r"（ ）", 1),
        (r"（　）", 1),
        (r"()", 1),
        (r"\left(\right)", 1),
        (r"\left( \right)", 1),
        (r"__", 1),
        (r"＿＿＿＿", 1),
        (r"\_\_\_\_", 1),
        (r"甲 _ 乙", 1),
        (r"\fillin 甲 （ ） 乙 \blank", 3),
    ]

    def test_count_table(self) -> None:
        for source, expected in self.CASES:
            with self.subTest(source=source):
                self.assertEqual(blank_slots.count_blanks(source), expected)
                self.assertEqual(question_parser.count_blanks(source), expected)

    def test_subscripts_and_protected_groups_are_not_blanks(self) -> None:
        for source in (r"$z _ { 1 }$", r"$R_+$", r"$R_{+}$", "a_b",
                       r"\label{a_b}", r"\text{a_b}", r"\underline{\text{（ ）}}"):
            with self.subTest(source=source):
                self.assertEqual(blank_slots.count_blanks(source), 0)


class RewriteTest(unittest.TestCase):
    def test_whole_math_span_loses_delimiters(self) -> None:
        self.assertEqual(rewrite(r"答案是 $\underline{\quad}$"), r"答案是 \fillin")
        self.assertEqual(rewrite(r"$\fillin$"), r"\fillin")
        self.assertEqual(rewrite(r"$$ \underline{\quad} $$"), r"\fillin")

    def test_embedded_blank_splits_math_span(self) -> None:
        self.assertEqual(rewrite(r"$x=\fillin+1$"), r"$x=$\fillin$+1$")
        self.assertEqual(rewrite(r"$f\left(\right)$"), r"$f$\fillin")
        self.assertEqual(rewrite(r"$a+\underline{\quad}+b$"),
                         r"$a+$\fillin$+b$")

    def test_never_emits_fillin_inside_math(self) -> None:
        for source in (r"$\fillin$", r"$x=\fillin+1$", r"$f\left(\right)$"):
            with self.subTest(source=source):
                for inner in math_innards(rewrite(source)):
                    self.assertNotIn(r"\fillin", inner)

    def test_rewrite_is_idempotent(self) -> None:
        for source in (r"答案是 $\underline{\quad}$", r"$x=\fillin+1$",
                       r"甲（ ）乙 \blank 丙", r"甲 \_\_\_\_ 乙"):
            with self.subTest(source=source):
                once = rewrite(source)
                self.assertEqual(rewrite(once), once)
                self.assertEqual(blank_slots.count_blanks(once),
                                 blank_slots.count_blanks(source))

    def test_fillin_parameters_are_consumed_with_warnings(self) -> None:
        out, warnings = blank_slots.rewrite(r"填 \fillin*[提示] 处", SLOT)
        self.assertEqual(out, r"填 \fillin 处")
        self.assertEqual(len(warnings), 2, warnings)
        self.assertTrue(any("星号" in item for item in warnings))
        self.assertTrue(any("提示" in item for item in warnings))
        self.assertEqual(blank_slots.rewrite(r"\fillin", SLOT), (r"\fillin", []))


class TrailingSlotTest(unittest.TestCase):
    """末尾作答位收敛：同一套空白口径，重复的手绘空位/`\\paren` 只留一个。"""

    def test_collapse_keeps_leftmost_and_reports_count(self) -> None:
        text, slot = blank_slots.collapse_trailing_slots(
            r"则 $m = (\qquad)$\paren")
        self.assertEqual(text, r"则 $m = (\qquad)$")
        self.assertIsNotNone(slot)
        self.assertEqual(slot.kind, blank_slots.KIND_SLOT_PAREN)
        self.assertEqual(slot.count, 2)
        text, slot = blank_slots.collapse_trailing_slots(
            r"则 $m = (\qquad)(\qquad)$")
        self.assertEqual(text, r"则 $m = (\qquad)$")
        self.assertEqual(slot.count, 2)
        self.assertEqual(blank_slots.collapse_trailing_slots(r"则 $m = (1,2)$"),
                         (r"则 $m = (1,2)$", None))

    def test_filled_paren_start(self) -> None:
        source = r"则 $m = (1,2)$"
        self.assertEqual(blank_slots.trailing_filled_paren(source),
                         source.index("("))
        self.assertEqual(blank_slots.trailing_filled_paren(r"则 $m = (\qquad)$"), -1)
        self.assertEqual(blank_slots.trailing_filled_paren(r"则 $m = $f(x)$"), -1)

    def test_strip_trailing_hand_slots_keeps_math_delimiter(self) -> None:
        r"""摘手绘空括号只吃括号本体：公式定界符 ``$`` 和句读必须留在原地。"""
        cases = [
            (r"则 $m = (\quad)$", r"则 $m = $"),
            (r"则 $m = (\quad)(\quad)$", r"则 $m = $"),
            (r"则 $m = (\quad)$。", r"则 $m = $。"),
            (r"则 $m = \left(\qquad\right)$", r"则 $m = $"),
            # 括号里有内容（(1,2)）是题面，不是作答位。
            (r"则 $m = (1,2)$", r"则 $m = (1,2)$"),
            (r"则 $m = $f(x)$", r"则 $m = $f(x)$"),
        ]
        for source, expected in cases:
            with self.subTest(source=source):
                self.assertEqual(blank_slots.strip_trailing_hand_slots(source), expected)
                self.assertEqual(
                    blank_slots.strip_trailing_hand_slots(expected), expected)

class SameSourceTest(unittest.TestCase):
    """数空与清洗同源：改写后 ``\\fillin`` 的个数必须等于数出来的空数。"""

    SAMPLES = [
        r"甲 \fillin 乙 （ ） 丙 \blank",
        r"$\underline{\quad}$ 与 \_\_\_\_",
        r"$x=\fillin+1$，$y=2$",
        r"甲 \underline{\hspace{2em}} 乙",
        r"$z _ { 1 }$ 没有空，只有 $R_+$",
    ]

    def test_count_matches_rewritten_tokens(self) -> None:
        for source in self.SAMPLES:
            with self.subTest(source=source):
                text = rewrite(source)
                self.assertEqual(text.count(r"\fillin"),
                                 question_parser.count_blanks(source))

    def test_answer_slot_uses_the_same_recognizer(self) -> None:
        for source in self.SAMPLES:
            with self.subTest(source=source):
                slot = question_text.clean_answer_slot(source, "fill_blank")
                self.assertEqual(slot["text"], rewrite(source))
                self.assertEqual(
                    slot["text"].count(r"\fillin"),
                    blank_slots.count_blanks(source))


if __name__ == "__main__":
    unittest.main()
