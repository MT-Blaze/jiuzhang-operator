"""三类内容规范化规则与解析入口回归。

覆盖：
- 罗马小问题头：小写 ``$(i)$`` / 大写 ``$(\\mathrm{I})$``、各种括号/空白/公式包裹变体、
  题头 vs 句中引用、紧凑答案、``f(x)`` / ``E(X)`` 等变量不误伤、幂等；
- 题头分值：()/（）/[]/【】 与本题/本小题/满分/共/小数/NBSP 等变体，只在最开头剥，
  不残留空行，不动句中与 ``（17分值）``；exam-zh 源码环境同步；
- 配图指代 regex 正反例；单选项图改判（角色/选项 image_ids/题干末尾独立图块/
  已有引用不重复/多选项不命中/无指代不命中/选项 Markdown 图迁移）；
- 新解析入口：``normalize_for_storage`` / ``normalize_stem_for_storage`` /
  ``clean_recognized_text`` / ``finalize_answer_slots`` / editor 文本入库与 AI 输出收口。
"""

from __future__ import annotations

import unittest

from app.core.content import (
    latex_normalize,
    question_markup,
    question_parser,
    question_rules,
    question_text,
)

try:
    from tests import editor_v2_support
except ModuleNotFoundError:  # pragma: no cover
    editor_v2_support = None


class RomanHeaderTest(unittest.TestCase):
    def test_lower_and_upper_variants(self) -> None:
        cases = {
            "(i) 求值": "$(i)$ 求值",
            "(ii)求值": "$(ii)$求值",
            "（iii）求值": "$(iii)$求值",
            "(iv)\n(v)\n(vi)\n(vii)\n(viii)\n(ix)\n(x)": "\n".join(
                f"$({name})$" for name in
                ("iv", "v", "vi", "vii", "viii", "ix", "x")),
            "($i$) 若": "$(i)$ 若",
            "$（i）$ 若": "$(i)$ 若",
            "$(i)$ 若": "$(i)$ 若",
            "$(\\mathrm{i})$ 若": "$(i)$ 若",
            "$\\left(ii\\right)$ 若": "$(ii)$ 若",
            "（Ⅰ）当": "$(\\mathrm{I})$当",
            "(II) 求": "$(\\mathrm{II})$ 求",
            "（Ⅲ）": "$(\\mathrm{III})$",
            "(I)": "$(\\mathrm{I})$",
            "($II$) 若": "$(\\mathrm{II})$ 若",
            "$(I)$": "$(\\mathrm{I})$",
            "$（Ⅰ）$": "$(\\mathrm{I})$",
            "$(\\mathrm{I})$": "$(\\mathrm{I})$",
            "$(\\mathrm{i})$": "$(i)$",
            "$(\\text{I})$": "$(\\mathrm{I})$",
            "$\\text{(I)}$": "$(\\mathrm{I})$",
            "$\\mathbf{(i)}$": "$(i)$",
            "$\\operatorname{(II)}$": "$(\\mathrm{II})$",
            "$\\left(I\\right)$": "$(\\mathrm{I})$",
            "$\\left(\\mathrm{I}\\right)$": "$(\\mathrm{I})$",
            "（X）": "$(\\mathrm{X})$",
        }
        for source, expected in cases.items():
            with self.subTest(source=source):
                out = question_rules.normalize_roman_labels(source)
                self.assertEqual(out, expected)
                self.assertEqual(question_rules.normalize_roman_labels(out), out)
                self.assertEqual(question_markup.normalize_labels(source), expected)

    def test_formula_split_and_compact_lists(self) -> None:
        cases = {
            "$(I) 6$": "$(\\mathrm{I})$ 6",
            "$(I)x^2+1$": "$(\\mathrm{I})$ $x^2+1$",
            "$(I) \\dfrac{1}{2}$": "$(\\mathrm{I})$ $\\dfrac{1}{2}$",
            "$(I) 5 (II)$ $x$": "$(\\mathrm{I})$ 5 $(\\mathrm{II})$ $x$",
            "$(I)$ $\\dfrac{4}{5}$ $(II)$ $\\dfrac{2}{3}$":
                "$(\\mathrm{I})$ $\\dfrac{4}{5}$ $(\\mathrm{II})$ $\\dfrac{2}{3}$",
            "（Ⅰ） $a$ （Ⅱ） $b$": "$(\\mathrm{I})$ $a$ $(\\mathrm{II})$ $b$",
            "（Ⅰ）略 （Ⅱ）靠近": "$(\\mathrm{I})$略 $(\\mathrm{II})$靠近",
        }
        for source, expected in cases.items():
            with self.subTest(source=source):
                self.assertEqual(question_rules.normalize_roman_labels(source), expected)

    def test_body_references_and_variables_untouched(self) -> None:
        for text in (
            "由（Ⅰ）可知", "由 $(I)$ 可得", "由(i)可知", "由 （Ⅱ） 得",
            "$f(x)$", "f(x)", "E(X)", "D(X)", "P(X)", "D （Ⅹ） = 1",
            "$E$ （Ⅹ） $= 1$", "$1(I)$", "$f(I)$", "(I+1)", "(1,2)",
            "(N - V)", "（17分值）",
        ):
            with self.subTest(text=text):
                out = question_rules.normalize_roman_labels(text)
                self.assertEqual(out, text)
        # 紧凑答案字段里 E$ （Ⅹ） 仍然不动
        self.assertEqual(
            question_rules.normalize_roman_labels(
                "$. E$ （Ⅹ） $= 1$", compact_answer=True),
            "$. E$ （Ⅹ） $= 1$")

    def test_headers_checklist_and_idempotent(self) -> None:
        text = "（本小题满分10分）解：\n\n（Ⅰ）$x$\n（Ⅱ）$y$"
        out = question_rules.normalize_roman_labels(text)
        self.assertEqual(out, "（本小题满分10分）解：\n\n$(\\mathrm{I})$ $x$\n$(\\mathrm{II})$ $y$")
        self.assertEqual(question_rules.normalize_roman_labels(out), out)


class ScoreMarkerTest(unittest.TestCase):
    def test_positive_variants(self) -> None:
        cases = {
            "（17分）已知函数": "已知函数",
            "(17分)已知函数": "已知函数",
            "（本小题满分 12 分）\n\n已知函数": "已知函数",
            "(本小题满分17分)已知": "已知",
            "（本题满分 15 分）已知": "已知",
            "（本小题 15 分）已知": "已知",
            "【本题满分15分】 已知": "已知",
            "[17分]已知": "已知",
            "（本大题共17分）已知": "已知",
            "（共 17 分）已知": "已知",
            "（满分 12.5 分）已知": "已知",
            "（17\u00a0分）\n\n已知": "已知",
            "　（本题满分15分）\n\n　已知": "已知",
        }
        for source, expected in cases.items():
            with self.subTest(source=source):
                out, marker = question_rules.strip_leading_score_marker(source)
                self.assertTrue(marker)
                self.assertEqual(out, expected)

    def test_negative_variants(self) -> None:
        for text in (
            "（17分值）已知", "已知（17分）", "（17分）",
            "（本小题满分的12分）题", "（第17分）题", "（17）题",
        ):
            with self.subTest(text=text):
                out, marker = question_rules.strip_leading_score_marker(text)
                self.assertEqual(out, text)
                self.assertEqual(marker, "")

    def test_source_env_only_leading_marker(self) -> None:
        source = "\\begin{question}\n（本题满分17分）(I) 已知 $x=1$\n\\end{question}"
        out, marker = question_rules.strip_score_in_source_env(source)
        self.assertTrue(marker)
        self.assertEqual(
            out,
            "\\begin{question}\n(I) 已知 $x=1$\n\\end{question}")
        untouched = "\\begin{question}\n已知（17分）$x$\n\\end{question}"
        self.assertEqual(question_rules.strip_score_in_source_env(untouched),
                         (untouched, ""))


class FigureReferenceTest(unittest.TestCase):
    def test_matches(self) -> None:
        for text in (
            "如图，求值", "图中阴影面积", "函数图象", "如图所示",
            "下图是展开图", "上图所示", "见图", "由图可知",
            "部分图象如图所示", "大致图象为", "图2中", "图①",
        ):
            with self.subTest(text=text):
                self.assertTrue(question_rules.figure_reference(text))

    def test_not_matches(self) -> None:
        for text in (
            "求值", "试图中寻找", "意图", "地图上的距离",
            "绘制图形", "蓝图", "构图", "数形结合",
        ):
            with self.subTest(text=text):
                self.assertFalse(question_rules.figure_reference(text))


class FigureReclassifyTest(unittest.TestCase):
    def _doc(self) -> dict:
        return {
            "id": "p_fig000000000001",
            "type": "single_choice",
            "stem": "如图，纪念碑高度为\\paren",
            "options": [
                {"key": "A", "content": "1"},
                {"key": "B", "content": "2"},
                {"key": "C", "content": "3"},
                {"key": "D", "content": "4", "image_ids": ["img_opt_4_d_0"]},
            ],
            "images": [{"id": "img_opt_4_d_0", "role": "option",
                        "option_key": "D", "uri": "/static/pending/pimg_a.png"}],
        }

    def test_reclassifies_single_option_image(self) -> None:
        doc = self._doc()
        stats = question_rules.reclassify_option_figures(doc)
        self.assertTrue(stats.hit)
        self.assertEqual(stats.option_key, "D")
        self.assertEqual(doc["images"][0]["role"], "stem")
        self.assertNotIn("option_key", doc["images"][0])
        self.assertEqual(doc["images"][0]["id"], "img_opt_4_d_0")
        self.assertNotIn("image_ids", doc["options"][3])
        self.assertTrue(doc["stem"].endswith(
            "\\paren\n\n![](/static/pending/pimg_a.png)"))
        # 幂等
        again = question_rules.reclassify_option_figures(doc)
        self.assertFalse(again.hit)
        self.assertEqual(doc["stem"].count("pimg_a.png"), 1)

    def test_other_options_with_images_not_touched(self) -> None:
        doc = self._doc()
        doc["options"][0]["image_ids"] = ["img_a"]
        doc["images"].append({"id": "img_a", "role": "option",
                              "option_key": "A", "uri": "/static/pending/a.png"})
        stats = question_rules.reclassify_option_figures(doc)
        self.assertFalse(stats.hit)
        self.assertEqual(doc["images"][0]["role"], "option")
        self.assertNotIn("![](", doc["stem"])

    def test_no_figure_reference_not_touched(self) -> None:
        doc = self._doc()
        doc["stem"] = "已知集合 $A=\\{1,2\\}$，则\\paren"
        stats = question_rules.reclassify_option_figures(doc)
        self.assertFalse(stats.hit)
        self.assertEqual(doc["images"][0]["role"], "option")
        self.assertEqual(doc["options"][3]["image_ids"], ["img_opt_4_d_0"])

    def test_existing_stem_reference_not_duplicated(self) -> None:
        doc = self._doc()
        doc["stem"] += "\n\n![](/static/pending/pimg_a.png)"
        stats = question_rules.reclassify_option_figures(doc)
        self.assertTrue(stats.hit)
        self.assertEqual(doc["stem"].count("pimg_a.png"), 1)
        self.assertNotIn("image_ids", doc["options"][3])

    def test_option_markdown_image_moves(self) -> None:
        doc = self._doc()
        doc["options"][3] = {"key": "D", "content": "4 ![](/static/pending/md.png)"}
        doc["images"] = []
        stats = question_rules.reclassify_option_figures(doc)
        self.assertTrue(stats.hit)
        self.assertEqual(doc["options"][3]["content"], "4")
        self.assertTrue(doc["stem"].endswith("![](/static/pending/md.png)"))

    def test_apply_document_rules_full_document(self) -> None:
        doc = {
            "id": "p_all000000000001",
            "type": "single_choice",
            "stem": "（17分）\n\n(I) 如图求值\\paren",
            "options": [
                {"key": "A", "content": "1"}, {"key": "B", "content": "2"},
                {"key": "C", "content": "3"},
                {"key": "D", "content": "4", "image_ids": ["img_d"]},
            ],
            "answer": {"kind": "choice", "choice_keys": ["A"], "final": "A",
                       "content": "（Ⅰ） $a$；（Ⅱ） $b$"},
            "solution": "解：（Ⅰ）先行；\n（Ⅱ）由（Ⅰ）可知",
            "images": [{"id": "img_d", "role": "option", "option_key": "D",
                        "uri": "/static/pending/d.png"}],
        }
        report = question_rules.apply_document_rules(doc)
        self.assertEqual(report.score_changed, 1)
        self.assertEqual(report.figure_docs, 1)
        self.assertEqual(doc["stem"],
                         "$(\\mathrm{I})$ 如图求值\\paren\n\n![](/static/pending/d.png)")
        self.assertEqual(doc["answer"]["content"],
                         "$(\\mathrm{I})$ $a$；$(\\mathrm{II})$ $b$")
        self.assertEqual(doc["solution"],
                         "解：$(\\mathrm{I})$先行；\n$(\\mathrm{II})$由（Ⅰ）可知")
        snapshot = repr(doc)
        question_rules.apply_document_rules(doc)
        self.assertEqual(repr(doc), snapshot)


class ParsingEntryIntegrationTest(unittest.TestCase):
    def test_host_storage_and_finalize_entries(self) -> None:
        self.assertEqual(
            latex_normalize.normalize_for_storage("(I) 求值"),
            "$(\\mathrm{I})$ 求值")
        self.assertEqual(
            latex_normalize.normalize_stem_for_storage("（17分）(i) 求值"),
            ("", "$(i)$ 求值"))
        out = question_text.clean_recognized_text(
            "（本小题满分 12 分）(I) 求 $x$", "solution", "题干")
        self.assertEqual(out["text"], "$(\\mathrm{I})$ 求 $x$")
        self.assertIn("score_header", out["rules"])
        self.assertIn("roman_subitem", out["rules"])

        cleaned, _issues = question_parser.clean_question({
            "type": "single_choice",
            "stem": "（17分）(I) 如图求值\\paren",
            "options": [
                {"key": "A", "content": "1"}, {"key": "B", "content": "2"},
                {"key": "C", "content": "3"},
                {"key": "D", "content": "4", "image_ids": ["img_opt_4_d_0"]},
            ],
            "images": [{"id": "img_opt_4_d_0", "role": "option",
                        "option_key": "D", "uri": "/static/uploads/clean.png"}],
        })
        self.assertEqual(
            cleaned["stem"],
            "$(\\mathrm{I})$ 如图求值\\paren\n\n![](/static/uploads/clean.png)")
        self.assertEqual(cleaned["images"][0]["role"], "stem")
        self.assertNotIn("image_ids", cleaned["options"][3])

        doc = {
            "type": "single_choice",
            "stem": "（17分）(I) 如图求值\\paren",
            "options": [
                {"key": "A", "content": "1"}, {"key": "B", "content": "2"},
                {"key": "C", "content": "3"},
                {"key": "D", "content": "4", "image_ids": ["img_opt_4_d_0"]},
            ],
            "answer": {"kind": "choice", "choice_keys": ["A"], "final": "A"},
            "solution": "（Ⅰ）由（Ⅰ）可知",
            "images": [{"id": "img_opt_4_d_0", "role": "option",
                        "option_key": "D", "uri": "/static/pending/x.png"}],
        }
        question_text.finalize_answer_slots(doc)
        self.assertEqual(
            doc["stem"],
            "$(\\mathrm{I})$ 如图求值\\paren\n\n![](/static/pending/x.png)")
        self.assertEqual(doc["solution"], "$(\\mathrm{I})$由（Ⅰ）可知")
        self.assertEqual(doc["images"][0]["role"], "stem")
        self.assertNotIn("image_ids", doc["options"][3])

    def test_editor_intake_and_ai_output_entries(self) -> None:
        if editor_v2_support is None:
            self.skipTest("editor 插件测试夹具不可用")
        editor_v2_support.install()
        from app.core.ingest.intake import text as intake_text
        from app.core.ingest.recognize import shared as recognize_shared

        document = intake_text._document(
            "（17分）(I) 求 $x$ 的值", [], "", 0, section="solution")
        self.assertEqual(document["stem"], "$(\\mathrm{I})$ 求 $x$ 的值")

        base = {
            "source": {"question_no": "4"},
            "images": [{"id": "img_opt_4_d_0", "role": "option",
                        "option_key": "D", "uri": "/static/pending/a.png"}],
        }
        question = {
            "type": "single_choice",
            "stem": "如图，求纪念碑高度",
            "options": [
                {"key": "A", "content": "1"}, {"key": "B", "content": "2"},
                {"key": "C", "content": "3"},
                {"key": "D", "content": "4", "image_ids": ["img_opt_4_d_0"]},
            ],
            "answer": "A",
        }
        merged = recognize_shared.document_from_ai(question, base)
        self.assertEqual(merged["images"][0]["role"], "stem")
        self.assertNotIn("image_ids", merged["options"][3])
        self.assertTrue(merged["stem"].endswith("![](/static/pending/a.png)"))


if __name__ == "__main__":
    unittest.main()
