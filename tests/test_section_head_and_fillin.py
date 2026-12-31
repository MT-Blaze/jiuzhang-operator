# -*- coding: utf-8 -*-
"""卷面大题标题剥离 + 填空题作答位补齐（2026-12-08 回归，B-0xx 十校卷第 11–13 题）。

病根两条，都在「识别结果落库」这条链上，与 MinerU 无关：

1. **大题标题被并进题干**：扫描卷的题块从「三、填空题：本题共 3 小题…」这一行起裁，
   标题就粘在题干最前面。标题是卷面导航，不是题干；它唯一的信息是题型。
2. **填空题的作答横线丢了**：原卷的 `______` 被 OCR 甩到下一个题块，题干末尾
   一根线都不剩，渲染出来就是「…的解集是」后面什么都没有。

修法都收在 `question_text.finalize_answer_slots`：先剥标题（信息落回 type），
再给「一个作答位都没有」的填空题补一个 `\\fillin`。四条写库入口（整卷回填 /
单题 AI 识别 / 重切 / 手工保存）本来都经过它，所以不需要第二条写库路。

运行：.venv/Scripts/python.exe -m unittest tests.test_section_head_and_fillin
"""

from __future__ import annotations

import unittest

from app.core.content import question_text

# 用户现场原文（第 12 题）：标题行 + 题号 + 公式 + 作答横线。
REPORTED_Q12 = (
    "三、填空题：本题共 3 小题，每小题 5 分，共 15 分。\n"
    "12. $(3\\dfrac{1}{3})^{-\\frac{1}{3}} - (\\sqrt{5})^{0}$ = ______"
)
# 第 13 题：横线整根丢在下一题块，题干止于「解集是」。
REPORTED_Q13 = (
    "三、填空题：本题共 3 小题，每小题 5 分，共 15 分。\n"
    "13. 若关于 $x$ 的不等式 $ax^{2}+bx+c>0$ 的解集是 $(-2,3)$，"
    "则关于 $x$ 的不等式 $cx^{2}+bx+a>0$ 的解集是"
)
# 池子里真实那一份（B-003）：标题与横线都已经被前面某一步吃掉，只剩公式。
POOL_Q12 = "$(3\\dfrac{1}{3})^{-\\dfrac{1}{3}}-(\\sqrt{5})^{0}$"
# B-001 第 13 题：整段只有一条标题，识别什么都没读回来。
TITLE_ONLY = "三、填空题：本题共4小题，每小题5\u00a0分，共20\u00a0分."


def _finalized(stem: str, kind: str = "fill_blank") -> str:
    document = {"stem": stem, "type": kind}
    question_text.finalize_answer_slots(document)
    return document["stem"]


class SectionHeadStripTest(unittest.TestCase):
    """标题剥离：只认串首编号，正文里的「选择题」三个字不碰。"""

    def test_01_reported_q12_title_is_stripped_and_line_kept(self) -> None:
        stripped = question_text.strip_section_heads(REPORTED_Q12)
        self.assertTrue(stripped["changed"])
        self.assertEqual(stripped["kind"], "fill_blank")
        self.assertEqual(
            stripped["text"],
            "12. $(3\\dfrac{1}{3})^{-\\frac{1}{3}} - (\\sqrt{5})^{0}$ = ______")
        self.assertNotIn("填空题：本题共", stripped["text"])
        self.assertNotIn("15 分", stripped["text"])

    def test_02_type_comes_from_the_title_without_leaking_text(self) -> None:
        for head, expected in (("一、选择题", "single_choice"),
                               ("二、多选题", "multiple_choice"),
                               ("三、填空题", "fill_blank"),
                               ("四、解答题", "solution"),
                               ("五、证明题", "proof")):
            with self.subTest(head=head):
                stripped = question_text.strip_section_heads(
                    head + "：本题共 2 小题，每小题 5 分，共 10 分.\n1. 已知 $x=1$")
                self.assertEqual(stripped["kind"], expected)
                self.assertEqual(stripped["text"], "1. 已知 $x=1$")
                self.assertNotIn(head, stripped["text"])

    def test_03_body_mentioning_choice_is_not_stripped(self) -> None:
        for stem in ("以下选择题中，正确的是（ ）",
                     "已知 $x=1$，且这道选择题的答案是 $\\fillin$",
                     "选择题的四个选项中只有一个正确。",
                     "一、选择题的解法在本节给出。"):
            with self.subTest(stem=stem):
                stripped = question_text.strip_section_heads(stem)
                self.assertFalse(stripped["changed"], stem)
                self.assertEqual(stripped["text"], stem)

    def test_04_score_note_and_following_instructions_are_part_of_the_title(self) -> None:
        stem = ("一、选择题：本题共 8 小题，每小题 5 分，共 40 分.\n"
                "在每小题给出的四个选项中，只有一项是符合题目要求的。\n"
                "1. 已知集合 $A=\\{1,2\\}$，则\\paren")
        stripped = question_text.strip_section_heads(stem)
        self.assertEqual(stripped["text"], "1. 已知集合 $A=\\{1,2\\}$，则\\paren")

    def test_05_title_only_stem_is_kept_whole(self) -> None:
        """整段只有标题：剥完是空串，契约不收；原样留着等重新识别，信息别丢。"""
        stripped = question_text.strip_section_heads(TITLE_ONLY)
        self.assertFalse(stripped["changed"])
        self.assertEqual(stripped["text"], TITLE_ONLY)
        self.assertEqual(stripped["kind"], "fill_blank")

    def test_06_strip_is_idempotent(self) -> None:
        once = question_text.strip_section_heads(REPORTED_Q12)
        twice = question_text.strip_section_heads(once["text"])
        self.assertEqual(twice["text"], once["text"])
        self.assertFalse(twice["changed"])

    def test_07_title_glued_to_question_number_on_same_line(self) -> None:
        """B-001 第 13 题的原卷区域文字：标题、题号、正文挤在同一行。"""
        stem = ("三、填空题：本题共 4 小题，每小题 5 分，共 20 分. "
                "13. 已知函数 $f(x)=\\ln(x+1)$，则 $f(\\lg x)<f(2)$ 的解集是")
        stripped = question_text.strip_section_heads(stem)
        self.assertEqual(stripped["kind"], "fill_blank")
        self.assertEqual(
            stripped["text"],
            "13. 已知函数 $f(x)=\\ln(x+1)$，则 $f(\\lg x)<f(2)$ 的解集是")

    def test_08_clean_recognized_text_reports_the_rule(self) -> None:
        out = question_text.clean_recognized_text(REPORTED_Q12, "fill_blank", "题干")
        self.assertIn("section_head", out["rules"])
        self.assertNotIn("填空题：本题共", out["text"])
        self.assertTrue(out["text"].startswith("12. "))

    def test_09_short_title_variants_and_full_width_spaces(self) -> None:
        cases = (("一、单项选择", "single_choice"),
                 ("二、多项选择", "multiple_choice"),
                 ("三、不定项选择", "multiple_choice"),
                 ("四、单选", "single_choice"),
                 ("五、多选", "multiple_choice"),
                 ("六、填空", "fill_blank"),
                 ("七、解答", "solution"),
                 ("八、证明", "proof"))
        for head, expected in cases:
            with self.subTest(head=head):
                stripped = question_text.strip_section_heads(
                    head + "：本题共 2 小题，每小题 5 分.\n1. 已知 $x=1$")
                self.assertEqual(stripped["kind"], expected)
                self.assertEqual(stripped["text"], "1. 已知 $x=1$")
        full_width = question_text.strip_section_heads(
            "\u3000一、\u3000单项选择题\u3000：本题共 2 小题.\n1. 甲")
        self.assertEqual(full_width["kind"], "single_choice")
        self.assertEqual(full_width["text"], "1. 甲")


class FillBlankSlotTest(unittest.TestCase):
    """填空题补作答位：只补「一个都没有」的填空，别的题型一条都不动。"""

    def test_01_reported_q13_gets_a_fillin(self) -> None:
        stem = _finalized(REPORTED_Q13)
        self.assertEqual(
            stem,
            "13. 若关于 $x$ 的不等式 $ax^{2}+bx+c\\gt0$ 的解集是 $(-2,3)$，"
            "则关于 $x$ 的不等式 $cx^{2}+bx+a\\gt0$ 的解集是\\fillin.")
        self.assertNotIn("填空题：本题共", stem)

    def test_02_pool_q12_bare_formula_gets_a_fillin(self) -> None:
        # 2026-12-27 口径：指数幂里的分式统一写 \frac（主级次 \dfrac 只在普通位置）。
        expected = POOL_Q12.replace("^{-\\dfrac{1}{3}}", "^{-\\frac{1}{3}}")
        self.assertEqual(_finalized(POOL_Q12), expected + " \\fillin.")

    def test_03_q12_keeps_its_own_blank(self) -> None:
        stem = _finalized(REPORTED_Q12)
        self.assertTrue(stem.endswith("= ______"), stem)
        self.assertNotIn("\\fillin", stem)
        self.assertNotIn("填空题：本题共", stem)

    def test_04_existing_slot_is_never_doubled(self) -> None:
        for stem, expected in (
                ("方程的解是\\fillin", "方程的解是\\fillin."),
                # 粘着正文的 \\fillinA：识别器不认它，但不能再补第二根
                ("则下列说法正确的是\\fillinA. 函数 $f(x)$ 无最大值",
                 "则下列说法正确的是\\fillinA. 函数 $f(x)$ 无最大值"),
                ("则 $m$ 的值是\\paren", "则 $m$ 的值是\\paren"),
                ("方程 $x+1=$ ___ ，求 $x$", "方程 $x+1=$ ___ ，求 $x$"),
                ("函数 $y=\\underline{\\quad}$ 的图象", "函数 $y=\\underline{\\quad}$ 的图象")):
            with self.subTest(stem=stem):
                self.assertEqual(_finalized(stem), expected)

    def test_05_solution_and_proof_are_left_alone(self) -> None:
        for kind in ("solution", "proof"):
            with self.subTest(kind=kind):
                stem = "已知 $a\\gt0$，$b\\gt0$，求证 $a+b\\geqslant 2\\sqrt{ab}$"
                self.assertEqual(_finalized(stem, kind), stem)

    def test_06_title_only_fill_blank_is_not_given_a_slot(self) -> None:
        """标题都被识别成题干了，再补一根横线只是把垃圾题装成填空题。"""
        self.assertEqual(_finalized(TITLE_ONLY), TITLE_ONLY)

    def test_07_idempotent(self) -> None:
        once = _finalized(REPORTED_Q13)
        twice = _finalized(once)
        self.assertEqual(twice, once)
        document = {"stem": REPORTED_Q13, "type": "fill_blank"}
        question_text.finalize_answer_slots(document)
        first = document["stem"]
        question_text.finalize_answer_slots(document)
        self.assertEqual(document["stem"], first)

    def test_08_missing_type_is_filled_from_the_title(self) -> None:
        document = {"stem": "三、填空题：本题共 2 小题，每小题 5 分，共 10 分.\n12. 答案"}
        question_text.finalize_answer_slots(document)
        self.assertEqual(document["type"], "fill_blank")
        self.assertEqual(document["stem"], "12. 答案\\fillin.")

    def test_09_solution_explicit_blanks_become_fillin(self) -> None:
        """B-006 Q19：解答题题干里 MinerU 转义的 \\_\\_\\_\\_ 也是空位，落成 \\fillin。"""
        stem = ("(2)在三个条件中任选一个,补充在下面问题的\\_\\_\\_\\_中,"
                "问题:是否存在实数m,使得\\_\\_\\_\\_?")
        document = {"stem": stem, "type": "solution"}
        question_text.finalize_answer_slots(document)
        self.assertEqual(
            document["stem"],
            "(2)在三个条件中任选一个,补充在下面问题的\\fillin中,"
            "问题:是否存在实数m,使得\\fillin?")
        self.assertEqual(_finalized(document["stem"], "solution"), document["stem"])
        clean = question_text.clean_recognized_text(stem, "solution", "题干")
        self.assertEqual(clean["text"], document["stem"])
        # 没有显性空位的解答题仍然一字不改，也不追加末尾作答位。
        plain = "已知 $a\\gt0$，$b\\gt0$，求证 $a+b\\geqslant 2\\sqrt{ab}$"
        self.assertEqual(_finalized(plain, "solution"), plain)

    def test_10_stray_dollar_delimiters_are_repaired(self) -> None:
        """B-006 Q19 解析：漏开 $ 的「③ 0 < m < 2$」与多出的「$;」要修直。"""
        broken = (
            "$① m=0$ 时，$x>1$；\n"
            "$② m<0$ 时，$x>1$ 或 $x\\lt\\dfrac{2}{m}$ $;\n"
            "③ 0 < m < 2$ 时， $1 \\lt x \\lt \\dfrac{2}{m}$ $; ④ m = 2$ 时，不等式无解；\n"
            "$⑤ m > 2$ 时， $\\dfrac{2}{m} \\lt x \\lt 1$ .")
        fixed = question_text.repair_stray_dollars(broken)
        self.assertIn("$x\\lt\\dfrac{2}{m}$;", fixed)
        self.assertIn("③ $0 < m < 2$ 时， $1 \\lt x \\lt \\dfrac{2}{m}$; ④ $m = 2$ 时", fixed)
        self.assertNotIn("$ $;", fixed)
        self.assertNotIn(" $;", fixed)
        self.assertEqual(question_text.repair_stray_dollars(fixed), fixed)
        doc = {"stem": "已知 $x=1$", "type": "solution", "solution": broken}
        question_text.finalize_answer_slots(doc)
        self.assertNotIn("<", doc["solution"])
        self.assertNotIn(">", doc["solution"])
        self.assertIn("③ $0 \\lt m \\lt 2$", doc["solution"])
        self.assertIn("$⑤ m \\gt 2$", doc["solution"])
        clean = question_text.clean_recognized_text(broken, "", "解析")
        self.assertIn("dollar_delimiter", clean["rules"])
        self.assertEqual(clean["text"], fixed)

    def test_10b_circled_labels_stay_outside_math_when_dollars_already_balanced(self) -> None:
        """B-071 Q7：① $y=f(x)$ 已有开定界，不能把 ① 包进公式变成 $① $y=…。"""
        line = (
            "① $y = f(x)$ 是偶函数；② $y = f(x)$ 在 "
            "$\\left(\\frac{\\pi}{2}, \\frac{3\\pi}{2}\\right)$ 上为减函数；\n"
            "③ $y = f(x)$ 在 $(\\pi, 2\\pi)$ 上为增函数；"
            "④ $y = f(x)$ 的最大值为 $2\\sqrt{2}$ .")
        fixed = question_text.repair_stray_dollars(line)
        self.assertEqual(fixed, line)
        self.assertNotIn("$①", fixed)
        self.assertNotIn("$③", fixed)
        self.assertNotIn("$②", fixed)
        clean = question_text.clean_recognized_text(line, "solution", "题干")
        self.assertEqual(clean["text"], line)

    def test_10c_letter_list_stray_dollar_is_merged(self) -> None:
        r"""B-082 Q8：角 $A, B, $C$ 多包一个 $（$A, B, C$ 被逗号误判成漏开定界）→ 合并回 $A, B, C$。"""
        cases = {
            "$A, B, $C$": "$A, B, C$",
            "$A,B,C, $D$": "$A,B,C, D$",
            "$E, F, G, $H$": "$E, F, G, H$",
            "$A, $B$ 两处": "$A, B$ 两处",
        }
        for broken, expected in cases.items():
            self.assertEqual(question_text.repair_stray_dollars(broken), expected)
            self.assertEqual(question_text.repair_stray_dollars(expected), expected)
        # 正常写法与真正漏开 $ 的标签修补都不能回退。
        normal = "若 $A, B, C$ 为内角，且 $A, B$, $C$ 均锐角"
        self.assertEqual(question_text.repair_stray_dollars(normal), normal)
        broken_label = "对于 $C$， $a+b+c=1$, C$ 正确"
        self.assertEqual(question_text.repair_stray_dollars(broken_label),
                         "对于 $C$， $a+b+c=1$, $C$ 正确")
        # Q8 全链路：错位 $ 修直后数学段对齐，\Delta ABC 同步收敛成 \triangle ABC。
        stem = ("在 $\\triangle ABC$ 中, 角 $A, B, $C$ 所对应的边分别为 $a, b, c$ , "
                "设 $\\Delta ABC$ 的面积为 $S$ , 若不等式 $\\lambda S \\lt c^{2} + 3ab$ 恒成立, "
                "则 $\\lambda$ 的取值范围是\\paren")
        clean = question_text.clean_recognized_text(stem, "single_choice", "题干")
        self.assertIn("dollar_delimiter", clean["rules"])
        self.assertIn("symbols", clean["rules"])
        self.assertIn("角 $A, B, C$ 所对应的边", clean["text"])
        self.assertIn("设 $\\triangle ABC$ 的面积为 $S$", clean["text"])
        self.assertNotIn("\\Delta", clean["text"])
        again = question_text.clean_recognized_text(clean["text"], "single_choice", "题干")
        self.assertFalse(again["changed"])

    def test_11_option_label_stray_dollar_and_symbol_standard(self) -> None:
        """B-008 Q9：`, C$ 正确` 漏开 $ 导致整段 $ 错位；比较符统一成 \\lt/\\gt。"""
        broken = (
            "对于 $A$，且 $a > 0$，$A$ 错误；\n"
            "对于 $C$， $a+b+c=a-5a-6a=-10a\\lt0$, C$ 正确;\n"
            "对于$D$，不等式 $cx^{2} - bx - a \\lt 0$，解得 $x < \\dfrac{1}{3}$ 或 $x > \\dfrac{1}{2}$ ，$D$错误.故选：$BC$")
        fixed = question_text.repair_stray_dollars(broken)
        self.assertIn("$C$ 正确;", fixed)
        self.assertIn("对于$D$，不等式 $cx^{2} - bx - a \\lt 0$", fixed)
        self.assertEqual(question_text.repair_stray_dollars(fixed), fixed)
        document = {"stem": "已知 $a > 0$，则\\paren", "type": "single_choice",
                    "options": [{"key": "A", "content": "$x < 1$"}],
                    "solution": broken}
        question_text.finalize_answer_slots(document)
        self.assertIn("$a \\gt 0$", document["stem"])
        self.assertEqual(document["options"][0]["content"], "$x \\lt 1$")
        self.assertIn("$C$ 正确;", document["solution"])
        self.assertIn("$a \\gt 0$", document["solution"])
        self.assertIn("$a+b+c=a-5a-6a=-10a\\lt0$", document["solution"])
        self.assertIn("$x \\lt \\dfrac{1}{3}$", document["solution"])
        self.assertIn("$x \\gt \\dfrac{1}{2}$", document["solution"])
        self.assertNotIn(">", document["solution"])
        self.assertNotIn("<", document["solution"])
        again = dict(document)
        question_text.finalize_answer_slots(again)
        self.assertEqual(again["stem"], document["stem"])
        self.assertEqual(again["solution"], document["solution"])


class _NeedsPlugin(unittest.TestCase):
    """插件识别出口的题型推断：标题只用来定题型，不留在题干里。"""

    @classmethod
    def setUpClass(cls) -> None:
        try:
            from tests import editor_v2_support  # noqa: F401
        except ModuleNotFoundError:
            import sys
            from pathlib import Path
            sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
            from tests import editor_v2_support  # noqa: F401


class IngestTypeFromTitleTest(_NeedsPlugin):
    def test_01_fill_blank_title_survives_a_lost_underline(self) -> None:
        from app.core.ingest.intake import text as intake_text

        document = intake_text._document(REPORTED_Q13, [], "", 0)
        self.assertEqual(document["type"], "fill_blank")
        self.assertNotIn("填空题：本题共", document["stem"])

    def test_02_multiple_choice_title_makes_multiple_choice(self) -> None:
        from app.core.ingest.intake import text as intake_text

        stem = ("二、多选题：本题共 3 小题，每小题 6 分，共 18 分.\n"
                "9. 下列命题正确的是（ ）")
        options = [{"key": key, "content": key} for key in ("A", "B", "C", "D")]
        document = intake_text._document(stem, options, "", 0)
        self.assertEqual(document["type"], "multiple_choice")
        self.assertNotIn("多选题：本题共", document["stem"])

    def test_03_plain_stem_stays_solution(self) -> None:
        from app.core.ingest.intake import text as intake_text

        document = intake_text._document("已知 $x=1$，求 $x^{2}$ 的值", [], "", 0)
        self.assertEqual(document["type"], "solution")
        self.assertEqual(document["stem"], "已知 $x=1$，求 $x^{2}$ 的值")

    def test_04_section_choice_is_authoritative_over_answer_letters(self) -> None:
        from app.core.ingest.intake import text as intake_text

        options = [{"key": key, "content": key} for key in ("A", "B", "C", "D")]
        warnings: list[str] = []
        document = intake_text._document(
            "1. 已知 $x=1$，则（ ）", options, "BC", 0,
            warnings=warnings, section="single_choice")
        self.assertEqual(document["type"], "single_choice")
        self.assertNotIn("answer", document, "单选收到两个字母必须拒绝写入")
        self.assertTrue(any("单选题答案必须恰好 1 个" in note for note in warnings))

        warnings = []
        document = intake_text._document(
            "2. 已知 $x=1$，则（ ）", options, "B", 0,
            warnings=warnings, section="multiple_choice")
        self.assertEqual(document["type"], "multiple_choice")
        self.assertNotIn("answer", document, "多选只收到一个字母必须拒绝写入")
        self.assertTrue(any("多选题答案必须是 2–8 个" in note for note in warnings))

    def test_05_section_title_wins_even_when_options_are_missing(self) -> None:
        from app.core.ingest.intake import text as intake_text

        warnings: list[str] = []
        document = intake_text._document(
            "9. 下列说法正确的是（ ）", [], "", 0,
            warnings=warnings, section="multiple_choice")
        self.assertEqual(document["type"], "multiple_choice")
        self.assertNotIn("answer", document)
        self.assertTrue(any("没有解析出选项" in note for note in warnings))

    def test_06_no_section_falls_back_to_structure(self) -> None:
        from app.core.ingest.intake import text as intake_text

        options = [{"key": key, "content": key} for key in ("A", "B", "C", "D")]
        single = intake_text._document("1. 已知 $x=1$（ ）", options, "B", 0)
        self.assertEqual(single["type"], "single_choice")
        self.assertEqual(single["answer"]["final"], "B")
        multi = intake_text._document("2. 已知 $x=1$（ ）", options, "BC", 0)
        self.assertEqual(multi["type"], "multiple_choice")
        self.assertEqual(multi["answer"]["final"], "BC")

    def test_07_section_title_between_questions_leaves_previous_stem(self) -> None:
        """文本/Word 链路：两题之间的大题标题只带题型，不粘进上一题题干。"""
        from app.core.ingest.intake import text as intake_text

        text = ("1. 甲题\nA. 1\nB. 2\n"
                "一、单项选择题：本题共 2 小题，每小题 5 分.\n"
                "2. 乙题\nA. 3\nB. 4\n"
                "二、填空题：本题共 1 小题，每小题 5 分.\n"
                "3. 丙题填 ____\n")
        documents, _warnings = intake_text.build_documents(text)
        self.assertEqual([doc["type"] for doc in documents],
                         ["single_choice", "single_choice", "fill_blank"])
        for document in documents:
            self.assertNotIn("单项选择题", document["stem"])
            self.assertNotIn("填空题", document["stem"])
            self.assertNotIn("本题共", document["stem"])


if __name__ == "__main__":
    unittest.main()
