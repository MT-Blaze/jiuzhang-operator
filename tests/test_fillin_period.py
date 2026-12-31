"""``\\fillin`` 规范化口径：独立宏后统一补标准半角句点 ``\\fillin.``。

运行：``.venv/Scripts/python.exe -m unittest tests.test_fillin_period``
"""

from __future__ import annotations

try:  # 录题后端已迁入插件：把模块名挂回历史路径供新解析入口断言复用
    from tests import editor_v2_support  # noqa: F401
except ModuleNotFoundError:
    import pathlib as _path
    import sys as _sys
    _sys.path.insert(0, str(_path.Path(__file__).resolve().parents[1]))
    from tests import editor_v2_support  # noqa: F401

import unittest

from app.core.content import latex_normalize, math_markdown, question_text
from app.core.ingest.intake import text as intake_text
from app.core.ingest.recognize import shared as recognize_shared


class EnsureFillinPeriodTest(unittest.TestCase):
    """规则 1–6 与幂等性：只补句点，不改其它命令/文本/代码/数学边界。"""

    CASES = (
        # 规则 1：句点类收敛成 \fillin.（去空白、统一半角）
        (r"答案为 \fillin", r"答案为 \fillin."),
        (r"答案为 \fillin。", r"答案为 \fillin."),
        (r"答案为 \fillin．", r"答案为 \fillin."),
        (r"答案为 \fillin .", r"答案为 \fillin."),
        (r"答案为 \fillin 。", r"答案为 \fillin."),
        ("答案为 \\fillin\t．", r"答案为 \fillin."),
        ("答案为 \\fillin\t．", r"答案为 \fillin."),
        ("答案为 \\fillin\u3000.", r"答案为 \fillin."),
        # 规则 4：末尾空白/行尾/换行
        (r"答案为 \fillin   ", r"答案为 \fillin."),
        ("答案为 \\fillin \n\n![]()", "答案为 \\fillin.\n\n![]()"),
        ("第一行 \\fillin  \n第二行", "第一行 \\fillin.\n第二行"),
        (r"只有一个 \fillin", r"只有一个 \fillin."),
        # 规则 2/3/5：分号、逗号、汉字、右括号、$ 边界不动
        (r"\fillin，后续", r"\fillin，后续"),
        (r"\fillin；后续", r"\fillin；后续"),
        (r"\fillin, 后续", r"\fillin, 后续"),
        (r"\fillin ; 后续", r"\fillin ; 后续"),
        (r"\fillin 的值", r"\fillin 的值"),
        (r"\fillin 条.", r"\fillin 条."),
        (r"\fillin)(\paren", r"\fillin)(\paren"),
        (r"\fillin $\mathbf{m}^3$", r"\fillin $\mathbf{m}^3$"),
        (r"\fillin $。", r"\fillin $。"),
        (r"\fillin$。", r"\fillin$。"),
        # 幂等：已经是 \fillin. 不再动
        (r"答案为 \fillin.", r"答案为 \fillin."),
        # 只认独立宏，不误伤字母后缀
        (r"\fillinform 与 \fillin_format", r"\fillinform 与 \fillin_format"),
        # 转义的反斜杠后不是宏
        (r"\\fillin", r"\\fillin"),
        # 代码围栏/行内代码里的示例不动
        ("`\\fillin` 与 `\\fillin。`", "`\\fillin` 与 `\\fillin。`"),
        ("```tex\n\\fillin\n```", "```tex\n\\fillin\n```"),
        ("`\\fillin` 之后 \\fillin", "`\\fillin` 之后 \\fillin."),
    )

    def test_rules_1_to_6(self) -> None:
        for source, expected in self.CASES:
            with self.subTest(source=source):
                self.assertEqual(math_markdown.ensure_fillin_period(source), expected)
                self.assertEqual(
                    math_markdown.ensure_fillin_period(expected), expected,
                    "二次执行必须字节不变")

    def test_multiple_slots_in_one_text(self) -> None:
        self.assertEqual(
            math_markdown.ensure_fillin_period(
                r"(1) \fillin； (2) \fillin。 (3) \fillin"),
            r"(1) \fillin； (2) \fillin. (3) \fillin.")

    def test_edit_count_matches_only_real_changes(self) -> None:
        self.assertEqual(math_markdown.fillin_period_edit_count(r"\fillin"), 1)
        self.assertEqual(math_markdown.fillin_period_edit_count(r"\fillin."), 0)
        self.assertEqual(math_markdown.fillin_period_edit_count(r"\fillin，"), 0)
        self.assertEqual(
            math_markdown.fillin_period_edit_count(r"\fillin。 \fillin"), 2)
        self.assertEqual(
            math_markdown.fillin_period_edit_count(r"\fillin . \fillin"), 2)

    def test_other_commands_and_delimiters_are_not_touched(self) -> None:
        text = r"\paren \underline{x} $x^2$ \textbf{甲} \fillin"
        self.assertEqual(
            math_markdown.ensure_fillin_period(text),
            r"\paren \underline{x} $x^2$ \textbf{甲} \fillin.")


class FillinMacroNormalizationTest(unittest.TestCase):
    def test_default_path_adds_period_after_macro_forms(self) -> None:
        cases = {
            r"\fillin": r"\fillin.",
            r"\fillin*": r"\fillin.",
            r"\fillin[提示]。": r"\fillin.",
            r"\fillin{}": r"\fillin.",
            r"\fillin{提示}。": r"\fillin.",
            "\\fillin * [提示] {}。": r"\fillin.",
            r"\underline{\hspace{2em}}": r"\fillin.",
            r"填 ____。": r"填 \fillin.",
            r"结论 \fillin，下一问 \fillin": r"结论 \fillin，下一问 \fillin.",
        }
        for source, expected in cases.items():
            with self.subTest(source=source):
                self.assertEqual(math_markdown.normalize_fillin_macro(source), expected)
                self.assertEqual(
                    math_markdown.normalize_fillin_macro(expected), expected)

    def test_punctuation_false_keeps_old_storage_boundary(self) -> None:
        self.assertEqual(
            math_markdown.normalize_fillin_macro(r"填 \fillin", punctuation=False),
            r"填 \fillin")
        # 新解析入口在调用方补 ensure_fillin_period
        self.assertEqual(
            latex_normalize.normalize_for_storage(r"填 \fillin"), r"填 \fillin.")

    def test_canonicalize_outside_math_keeps_math_spans(self) -> None:
        self.assertEqual(
            math_markdown.canonicalize_fillin_outside_math(
                r"$x=\fillin$ 与 \fillin"),
            r"$x=\fillin$ 与 \fillin.")
        self.assertEqual(
            math_markdown.canonicalize_fillin_outside_math(r"$a_1+_{23}$ 填 ____"),
            r"$a_1+_{23}$ 填 \fillin.")


class ParsingEntryPointsTest(unittest.TestCase):
    def test_normalize_for_storage_covers_all_fields(self) -> None:
        for source in (r"求值 \fillin", r"求值 \fillin。", r"求值 \fillin .",
                       r"求值 \fillin   "):
            with self.subTest(source=source):
                self.assertEqual(
                    latex_normalize.normalize_for_storage(source), r"求值 \fillin.")
        self.assertEqual(
            latex_normalize.normalize_for_storage(r"填 \fillin，再解 \fillin；最后 \fillin"),
            r"填 \fillin，再解 \fillin；最后 \fillin.")

    def test_clean_recognized_text_reports_and_is_idempotent(self) -> None:
        result = question_text.clean_recognized_text(
            r"则 $f(x)=$ \fillin", "fill_blank", "题干")
        self.assertEqual(result["text"], r"则 $f(x)=$ \fillin.")
        self.assertIn("fillin_period", result["rules"])
        again = question_text.clean_recognized_text(result["text"], "fill_blank", "题干")
        self.assertEqual(again["text"], result["text"])
        self.assertFalse(again["changed"])

    def test_finalize_covers_all_content_fields(self) -> None:
        document = {
            "type": "fill_blank",
            "stem": r"求值 \fillin",
            "prompt": r"问 \fillin",
            "options": [{"key": "A", "content": r"选项 \fillin"}],
            "answer": {"kind": "text", "content": r"答案 \fillin", "final": r"答案 \fillin"},
            "solution": r"解析 \fillin",
            "solutions": [{"content": r"另一解 \fillin"}],
            "source": {"question_no": "1", "body": r"来源 \fillin"},
        }
        question_text.finalize_answer_slots(document)
        self.assertEqual(document["stem"], r"求值 \fillin.")
        self.assertEqual(document["prompt"], r"问 \fillin.")
        self.assertEqual(document["options"][0]["content"], r"选项 \fillin.")
        self.assertEqual(document["answer"]["content"], r"答案 \fillin.")
        self.assertEqual(document["answer"]["final"], r"答案 \fillin.")
        self.assertEqual(document["solution"], r"解析 \fillin.")
        self.assertEqual(document["solutions"][0]["content"], r"另一解 \fillin.")
        self.assertEqual(document["source"]["body"], r"来源 \fillin.")
        snapshot = repr(document)
        question_text.finalize_answer_slots(document)
        self.assertEqual(repr(document), snapshot)

    def test_new_parse_entries_add_period(self) -> None:
        source = (
            "\\begin{question}\n"
            "集合 $A\\cup B$ 为 \\fillin\n"
            "\\end{question}\n"
            "\\begin{answer}\n"
            "$\\{1,2\\}$\n"
            "\\end{answer}\n"
            "\\begin{analysis}\n"
            "由并集定义可得 \\fillin。\n"
            "\\end{analysis}")
        documents, _warnings = intake_text.build_documents(source)
        self.assertEqual(len(documents), 1)
        self.assertEqual(documents[0]["stem"], "集合 $A\\cup B$ 为 \\fillin.")
        self.assertEqual(documents[0]["solution"], "由并集定义可得 \\fillin.")

        document = recognize_shared.document_from_ai({
            "type": "fill_blank",
            "stem": "求值 \\fillin",
            "options": [],
            "answer": "3",
            "solution": "解析 \\fillin",
        }, {}, task="ocr")
        self.assertEqual(document["stem"], "求值 \\fillin.")
        self.assertEqual(document["solution"], "解析 \\fillin.")


if __name__ == "__main__":
    unittest.main()
