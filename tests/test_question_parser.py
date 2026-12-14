"""录题清洗与解析（app/core/content/question_parser.py）契约测试：军令 #13 任务 4。

覆盖四块纯逻辑：LaTeX 定界符归一与脏文本清洗、选项剥离、填空答案提取、题干体检。
全部是字符串进/字符串出的纯函数，不碰数据库与网络。

运行：``.venv/Scripts/python.exe -m unittest tests.test_question_parser``
"""

from __future__ import annotations

import unittest

from app.core.content.question_parser import (
    clean_dirty_latex,
    clean_question,
    count_blanks,
    extract_answer,
    normalize_latex,
    parse_question,
    sanity_check,
    split_options,
)


class NormalizeLatexTest(unittest.TestCase):
    def test_01_backslash_delimiters_become_dollars(self) -> None:
        self.assertEqual(normalize_latex(r"求 \(x^2\) 的值"), "求 $x^2$ 的值")
        self.assertEqual(normalize_latex(r"\[x^2-1=0\]"), "$$x^2-1=0$$")

    def test_02_line_break_spacing_is_not_mistaken_for_display_math(self) -> None:
        source = r"$\begin{cases}a\\[1ex]b\end{cases}$"
        self.assertEqual(normalize_latex(source), source)

    def test_03_equivalent_symbols_unify_inside_math_only(self) -> None:
        self.assertEqual(normalize_latex(r"$\dfrac{1}{2}\leq x$"), r"$\dfrac{1}{2}\leqslant x$")
        self.assertEqual(normalize_latex(r"$\tfrac{3}{4}\geqslant y$"), r"$\dfrac{3}{4}\geqslant y$")
        self.assertEqual(normalize_latex(r"$a\neq b$"), r"$a\ne b$")
        # 正文里的同名字符串不是公式，不许改写
        self.assertEqual(normalize_latex(r"写作 \leq 的读法"), r"写作 \leq 的读法")

    def test_04_whitespace_and_invisible_characters_are_tidied(self) -> None:
        self.assertEqual(normalize_latex("  a\r\nb\u200b  \n\n\n\nc  "), "a\nb\n\nc")

    def test_05_normalization_is_idempotent(self) -> None:
        source = r"解 \(x\)：\[x=\dfrac{1}{2}\]"
        once = normalize_latex(source)
        self.assertEqual(normalize_latex(once), once)

    def test_06_non_string_input_is_tolerated(self) -> None:
        self.assertEqual(normalize_latex(None), "")  # type: ignore[arg-type]


class SplitOptionsTest(unittest.TestCase):
    def test_01_line_based_options_are_split_off(self) -> None:
        text = "下列各数中最大的一个是（  ）\nA. 1\nB. 2\nC. 3\nD. 4"
        result = split_options(text)
        self.assertTrue(result["split"])
        self.assertEqual(result["stem"], "下列各数中最大的一个是（  ）")
        self.assertEqual([item["label"] for item in result["options"]], ["A", "B", "C", "D"])
        self.assertEqual(result["options"][2]["text"], "3")

    def test_02_inline_options_are_split_off(self) -> None:
        result = split_options("选一个：A. 甲  B. 乙  C. 丙  D. 丁")
        self.assertTrue(result["split"])
        self.assertEqual(result["stem"], "选一个：")
        self.assertEqual([item["text"] for item in result["options"]], ["甲", "乙", "丙", "丁"])

    def test_02b_inline_after_closing_paren_is_split(self) -> None:
        text = ("4. 已知 $x \\in (0,1)$，则 $\\frac{1}{x} + \\frac{2}{1 - x}$ 的最小值为（ ）"
                "A. 6 B. $3 + 2\\sqrt{2}$ C. $2 + 2\\sqrt{3}$ D. 4")
        result = split_options(text)
        self.assertTrue(result["split"])
        self.assertEqual(result["stem"],
                         "4. 已知 $x \\in (0,1)$，则 $\\frac{1}{x} + \\frac{2}{1 - x}$ 的最小值为（ ）")
        self.assertEqual([item["label"] for item in result["options"]], ["A", "B", "C", "D"])
        self.assertEqual([item["text"] for item in result["options"]],
                         ["6", "$3 + 2\\sqrt{2}$", "$2 + 2\\sqrt{3}$", "4"])

    def test_02c_inline_two_options_stay_in_stem(self) -> None:
        result = split_options("题干 A. 甲 B. 乙")
        self.assertFalse(result["split"], "行内不足三连号不硬拆")
        self.assertIn("A. 甲", result["stem"])

    def test_02l_inline_three_consecutive_options_are_split(self) -> None:
        result = split_options("题干 A. 甲 B. 乙 C. 丙")
        self.assertTrue(result["split"], "三连号就要拆，缺项留给体检报告")
        self.assertEqual([item["label"] for item in result["options"]], ["A", "B", "C"])
        self.assertEqual(result["stem"], "题干")
        self.assertTrue(result["option_gap"])

    def test_02d_stem_letters_and_letter_lists_are_not_options(self) -> None:
        for text in ("已知集合 A、B、C、D 的关系，求 A 的元素个数",
                     "设 $A = \\{1,2,3\\}$，$B = \\{2,3\\}$，求 $A \\cap B$"):
            with self.subTest(text=text):
                self.assertFalse(split_options(text)["split"])

    def test_02e_inline_tail_after_options_is_not_swallowed(self) -> None:
        text = "题干（ ）A. 甲 B. 乙 C. 丙 D. 丁 解析：因为甲对"
        result = split_options(text)
        self.assertTrue(result["split"])
        self.assertEqual(result["options"][-1]["text"], "丁")
        self.assertIn("解析", result["tail"])

    def test_02f_dunhao_and_paren_inline_separators_are_recognized(self) -> None:
        dunhao = split_options("题干（ ）A、甲 B、乙 C、丙 D、丁")
        self.assertTrue(dunhao["split"])
        self.assertEqual([item["text"] for item in dunhao["options"]],
                         ["甲", "乙", "丙", "丁"])
        paren = split_options("题干（ ）(A) 甲 (B) 乙 (C) 丙 (D) 丁")
        self.assertTrue(paren["split"])
        self.assertEqual([item["label"] for item in paren["options"]],
                         ["A", "B", "C", "D"])

    def test_02g_markdown_section_heading_is_cut_from_last_option(self) -> None:
        text = "题干（ ）A. 4 B. 8 C. 16 D. 32\n\n## 二、多选题:本题共3小题"
        result = split_options(text)
        self.assertTrue(result["split"])
        self.assertEqual(result["options"][-1]["text"], "32")
        self.assertIn("二、多选题", result["tail"])

    def test_02h_glued_labels_with_answer_keep_tail(self) -> None:
        text = "题干（ ）$A$. 1 $B$. 2 $C$. 3 $D$. 4 【答案】B"
        result = split_options(text)
        self.assertTrue(result["split"])
        self.assertEqual([item["text"] for item in result["options"]],
                         ["$1$", "$2$", "$3$", "$4$"])
        self.assertIn("【答案】B", result["tail"])
        self.assertEqual(parse_question(text)["answer"], "B")

    def test_02i_glued_labels_with_solution_tail(self) -> None:
        text = "题干 $A$. 1 $B$. 2 $C$. 3 $D$. 4 解析：因为甲对"
        result = split_options(text)
        self.assertTrue(result["split"])
        self.assertEqual(result["options"][-1]["text"], "$4$")
        self.assertIn("解析", result["tail"])

    def test_02j_bare_letter_math_is_not_glued_options(self) -> None:
        for text in (
            "已知 $A$ 点、$B$ 点、$C$ 点、$D$ 点共圆，求半径",
            "设 $A$={1,2}，$B$={3}，$C$={4}，$D$={5}，判断关系",
            "已知 $A$ 表示甲，$B$ 表示乙，$C$ 表示丙，$D$ 表示丁",
        ):
            with self.subTest(text=text):
                result = split_options(text)
                self.assertFalse(result["split"])
                self.assertEqual(result["options"], [])

    def test_02k_glued_mathrm_labels_are_split(self) -> None:
        text = r"题干 \mathrm{A.} 1 \mathrm{B.} 2 \mathrm{C.} 3 \mathrm{D.} 4"
        result = split_options(text)
        self.assertTrue(result["split"])
        self.assertEqual([item["label"] for item in result["options"]],
                         ["A", "B", "C", "D"])
        self.assertEqual([item["text"] for item in result["options"]],
                         ["$1$", "$2$", "$3$", "$4$"])

    def test_03_full_width_labels_and_parens_are_recognized(self) -> None:
        text = "题干\nＡ．甲\nＢ．乙\nＣ．丙"
        result = split_options(text)
        self.assertTrue(result["split"])
        self.assertEqual([item["label"] for item in result["options"]], ["A", "B", "C"])

        paren = "题干\n（A）甲\n（B）乙"
        self.assertTrue(split_options(paren)["split"])

    def test_04_skipped_or_duplicated_labels_are_not_options(self) -> None:
        text = "题干\nA. 甲\nC. 丙"
        result = split_options(text)
        self.assertFalse(result["split"])
        self.assertEqual(result["options"], [])
        self.assertIn("A. 甲", result["stem"])

    def test_05_single_option_is_not_a_choice_list(self) -> None:
        result = split_options("题干\nA. 只有一个")
        self.assertFalse(result["split"])

    def test_06_markers_inside_math_do_not_count(self) -> None:
        text = "已知 $A. B.$ 是集合，求元素个数"
        result = split_options(text)
        self.assertFalse(result["split"])

    def test_07_explanation_after_options_is_not_swallowed(self) -> None:
        text = "题干\nA. 甲\nB. 乙\n解析：因为甲更小"
        result = split_options(text)
        self.assertEqual(result["options"][1]["text"], "乙")
        self.assertNotIn("解析", result["options"][1]["text"])

    def test_08_wrapped_option_text_keeps_its_second_line(self) -> None:
        text = "题干\nA. 甲说法\nB. 乙说法\n折叠过来的补充"
        result = split_options(text)
        self.assertTrue(result["split"])
        self.assertIn("折叠过来的补充", result["options"][1]["text"])

    def test_09_line_with_next_label_falls_back_to_inline(self) -> None:
        # B-013 第 12 题形状：C 行尾还夹着 D 标签，行式拆分不许把 D 吞进 C。
        text = "题干\nA. 甲\nB. 乙\nC. 丙 D. 丁"
        result = split_options(text)
        self.assertTrue(result["split"])
        self.assertEqual([item["label"] for item in result["options"]],
                         ["A", "B", "C", "D"])
        self.assertEqual([item["text"] for item in result["options"]],
                         ["甲", "乙", "丙", "丁"])

    def test_10_swallow_fallback_reports_gap_when_only_three(self) -> None:
        text = "题干\nA. 甲\nB. 乙 C. 丙"
        result = split_options(text)
        self.assertTrue(result["split"])
        self.assertEqual([item["text"] for item in result["options"]],
                         ["甲", "乙", "丙"])
        self.assertTrue(result["option_gap"])

    def test_11_label_inside_math_is_not_a_swallowed_option(self) -> None:
        # 选项正文公式里的 $D.$ 不是「下一项」标签，行式结果原样保留。
        result = split_options("题干\nA. 甲\nB. 乙\nC. $D. E.$ 是点")
        self.assertTrue(result["split"])
        self.assertEqual([item["label"] for item in result["options"]], ["A", "B", "C"])
        self.assertIn("$D. E.$", result["options"][2]["text"])


class TruncatedInlineOptionsTest(unittest.TestCase):
    """#OPTION-SPLIT-03：A 紧贴题干行尾、只有 A～C 三项的残卷。

    真实形态（第 4 题）：题干一行写到一半，A 直接挂在行尾，B/C 各自独立成行，
    D 在导入时丢了。旧口径按「行首 A 起」找不到首项、行内又要求四连号，
    于是整题退回纯文本并被 intake 降级成 solution；现在三连号就拆，
    缺项只报告，不改题型。
    """

    STEM = (r"4. 已知函数 $f(x)=x+2$，则 $f(3)=(\quad)$"
            " A. 3\n\nB. 5\n\nC. 7")

    def test_01_three_tail_options_are_split_off(self) -> None:
        result = split_options(self.STEM)
        self.assertTrue(result["split"])
        self.assertEqual([item["label"] for item in result["options"]], ["A", "B", "C"])
        self.assertEqual([item["text"] for item in result["options"]], ["3", "5", "7"])
        self.assertEqual(result["stem"], r"4. 已知函数 $f(x)=x+2$，则 $f(3)=(\quad)$")
        self.assertTrue(result["option_gap"], "缺第 4 项要留痕")
        self.assertIn("3 个选项", result["option_note"])

    def test_02_parse_keeps_options_and_reports_gap(self) -> None:
        parsed = parse_question(self.STEM)
        self.assertEqual([item["label"] for item in parsed["options"]], ["A", "B", "C"])
        codes = [item["code"] for item in parsed["issues"]]
        self.assertEqual(codes.count("option_labels"), 1, "缺项复用既有 option_labels")
        self.assertIn("3 项", parsed["issues"][0]["message"])

    def test_03_lone_a_in_prose_is_not_an_option(self) -> None:
        for text in ("因为方案 A. 可行，所以选甲", "方案 A. 可行", "选项 A. 3 之后没有别的标号"):
            with self.subTest(text=text):
                result = split_options(text)
                self.assertFalse(result["split"], "孤立 A. 不是选项")
                self.assertEqual(result["options"], [])

    def test_04_four_options_have_no_gap_flag(self) -> None:
        text = "题干 A. 甲 B. 乙 C. 丙 D. 丁"
        result = split_options(text)
        self.assertTrue(result["split"])
        self.assertEqual(len(result["options"]), 4)
        self.assertNotIn("option_gap", result)
        self.assertEqual(parse_question(text)["issues"], [])

    def test_05_three_glued_labels_stay_in_stem(self) -> None:
        # 卷进公式的标签兜底仍要四连号：三项更像正文里的定义，不硬拆。
        text = r"题干 $A$. 1 $B$. 2 $C$. 3"
        result = split_options(text)
        self.assertFalse(result["split"])
        self.assertEqual(result["options"], [])


class ExtractAnswerTest(unittest.TestCase):
    def test_01_bracket_label(self) -> None:
        result = extract_answer("题干\n【答案】42\n【解析】略")
        self.assertEqual(result["answer"], "42")
        self.assertTrue(result["matched"])

    def test_02_colon_label_keeps_latex(self) -> None:
        result = extract_answer("填空题\n答案：$x=1$")
        self.assertEqual(result["answer"], "$x=1$")
        self.assertEqual(result["body"], "填空题")

    def test_03_answer_stops_before_explanation(self) -> None:
        result = extract_answer("题干\n答案：3【解析】因为……")
        self.assertEqual(result["answer"], "3")

    def test_04_short_label_at_line_start(self) -> None:
        result = extract_answer("题干\n答：乙")
        self.assertEqual(result["answer"], "乙")

    def test_05_missing_answer_leaves_body_intact(self) -> None:
        result = extract_answer("题干没有答案")
        self.assertEqual(result["answer"], "")
        self.assertFalse(result["matched"])
        self.assertEqual(result["body"], "题干没有答案")

    def test_06_empty_answer_label_is_ignored(self) -> None:
        result = extract_answer("题干\n答案：\n")
        self.assertEqual(result["answer"], "")


class CountBlanksTest(unittest.TestCase):
    def test_01_underlines_and_underline_macro(self) -> None:
        self.assertEqual(count_blanks("甲是____，乙是____"), 2)
        self.assertEqual(count_blanks(r"甲是\underline{}"), 1)
        self.assertEqual(count_blanks("没有空"), 0)
        self.assertEqual(count_blanks(None), 0)  # type: ignore[arg-type]


class SanityCheckTest(unittest.TestCase):
    def codes(self, stem: str, options=None, answer: str = "") -> list[str]:
        return [item["code"] for item in sanity_check(stem, options, answer)]

    def test_01_clean_question_has_no_issue(self) -> None:
        self.assertEqual(self.codes(r"求 $x^2$ 的值"), [])

    def test_02_empty_stem(self) -> None:
        self.assertEqual(self.codes("   "), ["empty_stem"])

    def test_03_unbalanced_math(self) -> None:
        self.assertIn("unbalanced_math", self.codes("求 $x^2 的值"))

    def test_04_unbalanced_braces_inside_math(self) -> None:
        self.assertIn("unbalanced_braces", self.codes(r"$\frac{1}{2$"))

    def test_05_left_right_mismatch(self) -> None:
        self.assertIn("unbalanced_left_right", self.codes(r"$\left( x + 1$"))

    def test_06_unmatched_environment(self) -> None:
        self.assertIn("unmatched_environment", self.codes(r"$\begin{cases} x$"))

    def test_07_stray_html(self) -> None:
        self.assertIn("stray_html", self.codes("题干<script>alert(1)</script>"))

    def test_08_remote_image_is_rejected(self) -> None:
        self.assertIn("remote_asset", self.codes(r"$\includegraphics{https://a.test/x.png}$"))

    def test_09_option_problems(self) -> None:
        self.assertIn("option_labels", self.codes("题干", [{"label": "A", "text": "甲"}, {"label": "A", "text": "乙"}]))
        self.assertIn("empty_option", self.codes("题干", [{"label": "A", "text": "甲"}, {"label": "B", "text": " "}]))

    def test_10_answer_html(self) -> None:
        self.assertIn("stray_html_answer", self.codes("题干", None, "<b>3</b>"))

    def test_11_asset_scheme_is_a_local_asset_not_a_remote_url(self) -> None:
        self.assertNotIn("remote_asset", self.codes(r"$\includegraphics{asset://img_abc123}$"))
        self.assertNotIn("remote_asset", self.codes("图：![x](/static/uploads/a.png)"))
        self.assertIn("remote_asset", self.codes("图：![x](//cdn.test/a.png)"))


class CleanQuestionTest(unittest.TestCase):
    def document(self, **overrides) -> dict:
        document = {
            "schema_version": "2.0",
            "type": "single_choice",
            "stem": r"已知 \(x^2=1\)，则 $x$ 为（　　）",
            "options": [
                {"key": "A", "content": r"\(\dfrac{1}{2}\)"},
                {"key": "B", "content": "$1$"},
            ],
            "answer": {"kind": "choice", "choice_keys": ["B"], "final": "B"},
            "solution": r"由 \[x^2-1=0\] 得 $x=\pm1$。",
        }
        document.update(overrides)
        return document

    def test_01_every_text_field_is_normalized(self) -> None:
        cleaned, issues = clean_question(self.document())
        self.assertEqual(cleaned["stem"], "已知 $x^2=1$，则 $x$ 为（　　）")
        self.assertEqual(cleaned["options"][0]["content"], r"$\dfrac{1}{2}$")
        self.assertEqual(cleaned["solution"], "由 $$x^2-1=0$$ 得 $x=\\pm1$。")
        self.assertEqual(issues, [])

    def test_02_source_document_is_not_mutated(self) -> None:
        source = self.document()
        clean_question(source)
        self.assertIn(r"\(\dfrac{1}{2}\)", source["options"][0]["content"])

    def test_03_solution_issue_carries_its_own_prefix(self) -> None:
        _cleaned, issues = clean_question(self.document(solution=r"由 $\frac{1}{2$ 得"))
        self.assertEqual([item["code"] for item in issues], ["solution_unbalanced_braces"])

    def test_04_answer_html_is_reported(self) -> None:
        document = self.document()
        document["answer"] = {"kind": "text", "content": "<b>1</b>", "final": "1"}
        _cleaned, issues = clean_question(document)
        self.assertIn("stray_html_answer", [item["code"] for item in issues])

    def test_05_non_document_is_reported(self) -> None:
        cleaned, issues = clean_question("不是对象")  # type: ignore[arg-type]
        self.assertEqual(cleaned, "不是对象")
        self.assertEqual([item["code"] for item in issues], ["invalid_document"])

    def test_06_bare_number_dollars_are_unwrapped_in_every_field(self) -> None:
        """第 57 条：#CLEAN-DOLLAR-NUMBER-01 保存前清洗同样拆纯数字的 $，表达式不动。"""
        document = self.document(
            stem="已知有 $3$ 个，当 $n=3$ 时取到。",
            options=[{"key": "A", "content": "$3$"}, {"key": "B", "content": "$x=3$"}],
            answer={"kind": "text", "content": "$3$", "final": "$4$"},
            solution="所以答案是 $5$。",
        )
        cleaned, _issues = clean_question(document)
        self.assertEqual(cleaned["stem"], "已知有 3 个，当 $n=3$ 时取到。")
        self.assertEqual([option["content"] for option in cleaned["options"]], ["3", "$x=3$"])
        self.assertEqual(cleaned["answer"], {"kind": "text", "content": "3", "final": "4"})
        self.assertEqual(cleaned["solution"], "所以答案是 5。")
        self.assertIn("$3$", document["stem"], "入参不许被就地修改")


class DollarNumberCleanQuestionTest(unittest.TestCase):
    """#CLEAN-DOLLAR-NUMBER-01T：clean_question 各字段拆纯数字 $ 的集成断言。"""

    def test_fields_are_unwrapped_and_source_kept(self) -> None:
        document = {
            "stem": "已知有 $3$ 个",
            "solution": "答案 $3$",
            "options": [
                {"key": "A", "content": "$2x$"},
                {"key": "B", "content": "$5$"},
            ],
            "answer": {"kind": "text", "content": "$3$"},
        }
        cleaned, _issues = clean_question(document)
        self.assertEqual(cleaned["stem"], "已知有 3 个")
        self.assertEqual(cleaned["solution"], "答案 3")
        self.assertEqual([option["content"] for option in cleaned["options"]], ["$2x$", "5"])
        self.assertEqual(cleaned["answer"]["content"], "3")
        self.assertIsNot(cleaned, document)
        self.assertEqual(document["stem"], "已知有 $3$ 个")
        self.assertEqual(document["solution"], "答案 $3$")
        self.assertEqual(document["options"][1]["content"], "$5$")
        self.assertEqual(document["answer"]["content"], "$3$")


class ParseQuestionTest(unittest.TestCase):
    def test_01_end_to_end_pipeline(self) -> None:
        source = (
            "已知 \\(x^2-1=0\\)，下列哪个是正根？\n"
            "A. -1\nB. 1\nC. 0\nD. 2\n"
            "【答案】B\n【解析】略"
        )
        result = parse_question(source)
        self.assertEqual(result["stem"], "已知 $x^2-1=0$，下列哪个是正根？")
        self.assertEqual([item["label"] for item in result["options"]], ["A", "B", "C", "D"])
        self.assertEqual(result["answer"], "B")
        self.assertEqual(result["issues"], [])

    def test_02_fill_in_question_counts_blanks(self) -> None:
        result = parse_question("甲是____，乙是____。\n答案：3、4")
        self.assertEqual(result["blanks"], 2)
        self.assertEqual(result["answer"], "3、4")
        self.assertEqual(result["options"], [])

    def test_03_dirty_input_is_reported_not_repaired(self) -> None:
        result = parse_question("求 $x 的值")
        self.assertIn("unbalanced_math", [item["code"] for item in result["issues"]])


class CleanDirtyLatexTest(unittest.TestCase):
    """军令 #21 任务四：把 paper-gen 渲染链认得的脏写法收敛成契约口径。"""

    def test_01_delimiters_and_symbols(self) -> None:
        result = clean_dirty_latex(r"求 \(x\) 与 \[y=\dfrac{1}{2}\] 的值")
        self.assertEqual(result["text"], r"求 $x$ 与 $$y=\dfrac{1}{2}$$ 的值")
        self.assertTrue(result["changed"])
        self.assertIn("delimiters", result["rules"])
        self.assertIn(r"\dfrac{1}{2}", result["text"], "大号分式是统一写法，不再改小")

    def test_02_text_macros_become_markdown(self) -> None:
        result = clean_dirty_latex(r"\textbf{注意}：\textit{只填一个} \emph{空}")
        self.assertEqual(result["text"], "**注意**：*只填一个* *空*")
        for rule in ("textbf", "textit", "emph"):
            self.assertIn(rule, result["rules"])

    def test_03_fillin_displaystyle_and_lists(self) -> None:
        source = "解：\n\\begin{enumerate}\n\\item $\\displaystyle x=1$\n\\item 填空 \\fillin\n\\end{enumerate}"
        result = clean_dirty_latex(source)
        # 源码态 \fillin 是占位命令，原样保留；不折算成下划线，也不误包 $...$
        self.assertIn("\\fillin", result["text"])
        self.assertNotIn("＿＿＿＿", result["text"])
        self.assertNotIn("displaystyle", result["text"])
        self.assertNotIn("\\begin{enumerate}", result["text"])
        self.assertIn("· $x=1$", result["text"])
        self.assertIn("· 填空 \\fillin", result["text"])
        for rule in ("displaystyle", "list"):
            self.assertIn(rule, result["rules"])
        # 真正需要改写的空位仍会登记 fillin 规则
        converted = clean_dirty_latex("填 ＿＿＿＿")
        self.assertEqual(converted["text"], "填 \\fillin")
        self.assertIn("fillin", converted["rules"])

    def test_04_choices_block_becomes_option_list(self) -> None:
        source = "下列哪个正确？\n\\begin{choices}\n\\item \\(1\\)\n\\item 2\n\\item \\(\\dfrac{3}{2}\\)\n\\end{choices}"
        result = clean_dirty_latex(source)
        self.assertEqual(result["text"], "下列哪个正确？")
        self.assertEqual([item["key"] for item in result["options"]], ["A", "B", "C"])
        self.assertEqual(result["options"][2]["content"], r"$\dfrac{3}{2}$")
        self.assertIn("choices", result["rules"])

    def test_05_line_break_spacing_is_not_a_delimiter(self) -> None:
        source = r"$\begin{cases}a\\[1ex]b\end{cases}$"
        result = clean_dirty_latex(source)
        self.assertEqual(result["text"], source)
        self.assertEqual(result["rules"], [])
        self.assertFalse(result["changed"])

    def test_06_idempotent_and_tolerant(self) -> None:
        once = clean_dirty_latex(r"\textbf{甲} \(x\) \fillin")["text"]
        twice = clean_dirty_latex(once)
        self.assertEqual(twice["text"], once)
        self.assertFalse(twice["changed"])
        empty = clean_dirty_latex(None)  # type: ignore[arg-type]
        self.assertEqual(empty, {"text": "", "changed": False, "rules": [],
                                 "options": [], "warnings": []})

    def test_07_tabular_is_left_to_the_renderer(self) -> None:
        source = r"$\begin{tabular}{cc}甲&乙\end{tabular}$"
        self.assertEqual(clean_dirty_latex(source)["text"], source)


if __name__ == "__main__":
    unittest.main()
