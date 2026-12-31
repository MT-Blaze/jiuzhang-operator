"""整卷文本回填（2026-12-08）：云端清单是真相，裁图只挂图。

实测缺陷（B-003 吉林黑龙江十校）：本地切题把第 15 题切在第（1）问就断了，
第（2）问落进第 16 题的裁图；题干由裁图逐题重认，第 15 题就只剩（1）。
本模块盯三件事：

1. 切块边界不把大题标题带进题块（标题只留在上一题的块尾或整行丢弃）；
2. 整卷块里两问完整时，回填出来的题干也完整，来源标记是 whole；
3. 整卷文本缺这一题号时退回裁图识别，来源标记是 crop 并留一条说明；
   题号对不上绝不硬配。

运行：.venv/Scripts/python.exe -m unittest tests.test_whole_text_backfill
"""

from __future__ import annotations

try:  # 录题后端已迁入插件：把模块名挂回历史路径供断言复用
    from tests import editor_v2_support  # noqa: F401
except ModuleNotFoundError:  # 直接按脚本路径运行时补一次仓库根
    import sys as _sys, pathlib as _path
    _sys.path.insert(0, str(_path.Path(__file__).resolve().parents[1]))
    from tests import editor_v2_support  # noqa: F401

import hashlib
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from app.core.ingest import route as ingest_route
from app.core.ingest.recognize import (ai as recognize_ai, mineru_extract,
                                       mineru_whole, shared as recognize_shared,
                                       whole_anchor, whole_prefetch, whole_text)

# 第 15 题原卷两问（(2) 在 PDF 文本层里紧跟 (1)，裁图边界正好切在中间）。
Q15_BLOCK = ("15. 已知集合 $A=\\{x\\mid 3-x>1\\}$，$B=\\{x\\mid 2a-3<x<2a+5\\}$.\n"
             "（1）当 $a=1$ 时，求 $A\\cap B$；\n"
             "（2）若 $(\\complement_{R} A)\\cap B=\\varnothing$，求 $a$ 的取值范围.")


def _markdown(*blocks: str) -> str:
    return "\n".join(blocks) + "\n"


def _item(number: str, stem: str = "裁图认出来的残缺题干") -> dict:
    return {"id": "p_" + number, "page_no": 3,
            "question": {"stem": stem, "source": {"question_no": number},
                         "images": [{"uri": "/static/pending/pimg_%s.png" % number}]}}


def _binding() -> SimpleNamespace:
    return SimpleNamespace(base_url="https://mineru.test", api_key="k", model="mineru")


class SplitBoundaryTest(unittest.TestCase):
    """大题标题是卷面导航，不许进题块；题号才是块边界。"""

    def test_section_title_line_is_dropped_not_stuck_to_next_question(self) -> None:
        text = _markdown("11. 甲题", "A. 1", "B. 2",
                         "三、填空题：本题共 3 小题，每小题 5 分，共 15 分.",
                         "12. 乙题", "13. 丙题")
        blocks = dict(mineru_whole.split_markdown(text))
        self.assertEqual(sorted(blocks), [11, 12, 13])
        self.assertNotIn("填空题", blocks[12])
        self.assertNotIn("填空题", blocks[11])
        self.assertTrue(blocks[12].startswith("12."))

    def test_markdown_heading_style_section_title_also_dropped(self) -> None:
        text = _markdown("11. 甲题", "## 三、填空题：本题共 3 小题，每小题 5 分",
                         "12. 乙题")
        blocks = dict(mineru_whole.split_markdown(text))
        self.assertNotIn("填空题", blocks[12])
        self.assertNotIn("填空题", blocks[11])

    def test_title_glued_to_previous_line_stays_with_previous_block(self) -> None:
        # MinerU 把标题接在上一题选项行尾时，标题只留在上一题块尾，绝不越界。
        text = _markdown("11. 甲题", "A. 1 B. 2 三、填空题：本题共 3 小题", "12. 乙题")
        blocks = dict(mineru_whole.split_markdown(text))
        self.assertNotIn("填空题", blocks[12])
        self.assertTrue(blocks[12].startswith("12."))

    def test_answer_area_repeated_section_title_still_stops(self) -> None:
        text = _markdown("## 一、单选题", "1. 甲", "## 一、单选题", "1-3 ABC")
        self.assertEqual([number for number, _ in mineru_whole.split_markdown(text)], [1])


class InlineOptionGlueTest(unittest.TestCase):
    """B-002 第 11 题：MinerU 把 C 项标签紧贴在 B 项末尾（``最小值为1C.``）。

    窄修复只补一个空格：整行凑齐 A→B→C→D 连续链才处理；公式内部、
    LaTeX 命令名与已正常分隔的文本一个字都不改。
    """

    # 与批次 B-002 route_json.whole_markdown 里第 11 题原块逐字一致。
    REAL_Q11 = (
        "11. 数学家，近代数学奠基者之一，享有“数学王子”的称号，他和阿基米德，牛顿并列为"
        "世界三大数学家，用其名字命名的“高斯函数”为：对于实数 $x$ ，符号 $[x]$ 表示不超过"
        " $x$ 的最大整数，则 $y = [x]$ 称为高斯函数，例如 $[\\mathrm{e}] = 2$ ，"
        " $[-1.8] = -2$ ，定义函数 $f(x) = x - [x]$ ，则下列说法正确的是（）"
        "A. 函数 $f(x)$ 无最大值 B. 函数 $f(x)$ 的最小值为1C. 函数 $f(x)$ 在 $(-2, -1)$ 上递增 "
        "D. $f(x + 1) = f(x)$")

    def test_01_real_line_is_restored_and_parses_four_options(self) -> None:
        document, refs = whole_anchor.document_of_with_images(
            self.REAL_Q11, 11, "multiple_choice")
        self.assertEqual([option["key"] for option in document["options"]],
                         ["A", "B", "C", "D"])
        self.assertEqual(document["type"], "multiple_choice")
        self.assertEqual(refs, {})
        self.assertIn("最小值为1", document["options"][1]["content"])
        self.assertIn("上递增", document["options"][2]["content"])
        self.assertNotIn("C.", document["options"][1]["content"])

    def test_02_text_only_entry_also_restores(self) -> None:
        document = whole_anchor.document_of(self.REAL_Q11, 11, "multiple_choice")
        self.assertEqual([option["key"] for option in document["options"]],
                         ["A", "B", "C", "D"])

    def test_03_only_glued_label_gets_one_space(self) -> None:
        self.assertEqual(
            whole_anchor._restore_inline_option_gaps("A. 1 B. 2 3C. 3 D. 4"),
            "A. 1 B. 2 3 C. 3 D. 4")

    def test_04_properly_separated_text_is_untouched(self) -> None:
        source = "A. 1 B. 2 C. 3 D. 4"
        self.assertEqual(whole_anchor._restore_inline_option_gaps(source), source)

    def test_05_formula_internal_letters_are_untouched(self) -> None:
        source = "A. 1 B. $x=2C.$ C. 3 D. 4"
        self.assertEqual(whole_anchor._restore_inline_option_gaps(source), source)

    def test_06_incomplete_chain_is_not_guessed(self) -> None:
        for source in ("A. 1 B. 2 3C. 3", "A. 1 B. 2 ABC. 3 D. 4"):
            self.assertEqual(whole_anchor._restore_inline_option_gaps(source), source)

    def test_07_later_lines_use_absolute_offsets(self) -> None:
        source = "题干第一行\nA. 1 B. 2 3C. 3 D. 4"
        self.assertEqual(whole_anchor._restore_inline_option_gaps(source),
                         "题干第一行\nA. 1 B. 2 3 C. 3 D. 4")


class RealGluedOptionBackfillTest(unittest.IsolatedAsyncioTestCase):
    """真实行走完整回填：第 11 题不再被契约拒收成占位壳。"""

    async def test_whole_run_fills_q11_with_four_options(self) -> None:
        captured: dict = {}

        def save_back(_item, document, _batch_id, origin, _failure=None,
                      **_kwargs) -> bool:
            captured["document"] = document
            captured["origin"] = origin
            return True

        item = {"id": "p11", "page_no": 3,
                "question": {"stem": "（自动切题：原卷第 3 页第 11 题）",
                             "source": {"question_no": "11"}}}
        with mock.patch.object(mineru_extract, "extract_batch",
                               return_value=[{"ok": True,
                                              "markdown": "## 二、多选题\n"
                                                          + InlineOptionGlueTest.REAL_Q11 + "\n"}]), \
                mock.patch.object(mineru_whole.ai_backfill, "mode",
                                  return_value="rule"), \
                mock.patch.object(whole_anchor, "region_anchors", return_value={}), \
                mock.patch.object(mineru_whole.ai_usage, "record"), \
                mock.patch.object(recognize_shared, "save_back", side_effect=save_back):
            result = await mineru_whole._run_whole(
                "B-002", [item], [0], _binding(), {}, None,
                {"ok": True, "name": "原卷.pdf", "data": b"%PDF", "pages": 1})
        self.assertTrue(result["ok"])
        self.assertEqual(result["filled"], 1)
        self.assertEqual(captured["origin"], "ingest.mineru")
        self.assertEqual([option["key"] for option in captured["document"]["options"]],
                         ["A", "B", "C", "D"])
        self.assertEqual(captured["document"]["type"], "multiple_choice")


class WholeBlockDocumentTest(unittest.TestCase):
    """整卷块 → 契约题目：一个字的正文都不丢，(2) 问跟着 (1) 走。"""

    def test_two_part_question_keeps_both_parts(self) -> None:
        document = whole_anchor.document_of(Q15_BLOCK, 15)
        self.assertIn("（1）", document["stem"])
        self.assertIn("（2）", document["stem"])
        self.assertIn("求 $a$ 的取值范围", document["stem"])
        self.assertEqual(document["source"]["question_no"], "15")

    def test_question_number_is_stripped_from_stem(self) -> None:
        document = whole_anchor.document_of(Q15_BLOCK, 15)
        self.assertFalse(document["stem"].startswith("15"))


class OptionImageTest(unittest.TestCase):
    """选项图：图片引用写在选项里时，按 A–D 挂回 image_ids 与 assets。"""

    PNG = b"\x89PNG\r\n\x1a\n" + b"option-image"
    BLOCK = ("4. 函数 $f(x)$ 的大致图象是\n"
             "A. ![](images/a.png)\n"
             "B. ![](images/b.png)\n"
             "C. ![](images/c.png)\n"
             "D. ![](images/d.png)")

    def test_document_keeps_option_image_refs(self) -> None:
        document, refs = whole_anchor.document_of_with_images(self.BLOCK, 4)
        self.assertEqual([option["key"] for option in document["options"]],
                         ["A", "B", "C", "D"])
        for option in document["options"]:
            self.assertEqual(option["content"], "")
        self.assertEqual(refs["A"], ["images/a.png"])
        self.assertEqual(refs["D"], ["images/d.png"])

    def test_attach_option_images_builds_contract_and_assets(self) -> None:
        document, refs = whole_anchor.document_of_with_images(self.BLOCK, 4)
        package = {refs[key][0]: self.PNG for key in "ABCD"}
        assets = whole_anchor.attach_option_images(document, refs, package)
        self.assertEqual(len(document["images"]), 4)
        self.assertEqual(len(assets), 4)
        for option in document["options"]:
            self.assertEqual(len(option["image_ids"]), 1)
            image = next(item for item in document["images"]
                         if item["id"] == option["image_ids"][0])
            self.assertEqual(image["role"], "option")
            self.assertEqual(image["option_key"], option["key"])
            self.assertEqual(image["uri"], "")
        self.assertTrue(all(asset["data_url"].startswith("data:image/png;base64,")
                            for asset in assets))

    def test_missing_or_non_image_bytes_are_skipped(self) -> None:
        document, refs = whole_anchor.document_of_with_images(self.BLOCK, 4)
        assets = whole_anchor.attach_option_images(
            document, refs, {"images/a.png": b"not-an-image"})
        self.assertEqual(assets, [])
        self.assertEqual(document.get("images"), [])


class Q4OptionImageFallbackTest(unittest.TestCase):
    """B-001 第 4 题：四幅图选项丢了 A/B 标签、图另起一行。

    原卷「大致图象为（）」+ 四幅图；MinerU 输出两行裸图 + C./D. 标签分行图。
    修完要求：补成 A–D 四选项、四张选项图绑定、题型选择题；混入正文时不动。
    """

    PNG = b"\x89PNG\r\n\x1a\n" + b"q4-image"
    BLOCK = ("4. 函数 $f(x) = \\frac{\\mathrm{e}^x - \\mathrm{e}^{-x}}{x^2 + 1}$"
             " 在 $[-3, 3]$ 上的大致图象为（）\n\n"
             "![](images/a.jpg)\n\n![](images/b.jpg)\n\n"
             "C.  \n![](images/c.jpg)\n\nD.\n\n![](images/d.jpg)")

    def test_01_canonicalize_fills_missing_ab_and_binds_every_image(self) -> None:
        document, refs = whole_anchor.document_of_with_images(self.BLOCK, 4)
        self.assertEqual(document["type"], "single_choice")
        self.assertEqual([option["key"] for option in document["options"]],
                         ["A", "B", "C", "D"])
        self.assertEqual(refs["A"], ["images/a.jpg"])
        self.assertEqual(refs["B"], ["images/b.jpg"])
        self.assertEqual(refs["C"], ["images/c.jpg"])
        self.assertEqual(refs["D"], ["images/d.jpg"])
        packaged = {ref: self.PNG for items in refs.values() for ref in items}
        assets = whole_anchor.attach_option_images(document, refs, packaged)
        self.assertEqual(len(assets), 4)
        for option in document["options"]:
            self.assertEqual(len(option["image_ids"]), 1)
            image = next(item for item in document["images"]
                         if item["id"] == option["image_ids"][0])
            self.assertEqual(image["role"], "option")
            self.assertEqual(image["option_key"], option["key"])

    def test_02_ambiguous_leading_count_is_not_guessed(self) -> None:
        block = ("4. 大致图象为（）\n\n![](images/b.jpg)\n\n"
                 "C.\n![](images/c.jpg)\n\nD.\n![](images/d.jpg)")
        document, refs = whole_anchor.document_of_with_images(block, 4)
        # 首标签 C 前只有 1 张图：分不清是 A 缺图还是 B 丢标签，整块不动。
        self.assertEqual(document.get("options") or [], [])
        self.assertEqual(refs, {})
        self.assertEqual(document["type"], "single_choice")

    def test_03_plain_text_in_option_area_blocks_canonicalization(self) -> None:
        block = self.BLOCK + "\n\n这是一段不属于选项的解析正文。"
        document, refs = whole_anchor.document_of_with_images(block, 4)
        # 混入正文就整块不动：宁可选项缺失，也不把解析正文搬成选项。
        self.assertEqual(document.get("options") or [], [])

    def test_04_labels_without_images_still_are_choice(self) -> None:
        document = whole_anchor.document_of("4. 大致图象为（）\n\nC.\n\nD.", 4)
        self.assertEqual(document["type"], "single_choice")
        self.assertEqual(document.get("options") or [], [])

    def test_05_single_option_mark_does_not_flip_fill_blank(self) -> None:
        document = whole_anchor.document_of("4. 已知 $a>0$，填 ____。\n\nA.", 4)
        self.assertEqual(document["type"], "fill_blank")

    def test_06_unlabelled_option_figures_bind_in_order(self) -> None:
        block = ("4. 函数的大致图象为（）\n\n![](images/a.jpg)\n\n"
                 "![](images/b.jpg)\n\n![](images/c.jpg)\n\n![](images/d.jpg)")
        document, refs = whole_anchor.document_of_with_images(block, 4)
        self.assertEqual(document["type"], "single_choice")
        self.assertEqual([option["key"] for option in document["options"]],
                         ["A", "B", "C", "D"])
        self.assertEqual(refs["A"], ["images/a.jpg"])
        self.assertEqual(refs["D"], ["images/d.jpg"])

    def test_07_two_figures_without_answer_slot_are_not_options(self) -> None:
        block = "4. 观察下列两幅图，说明理由。\n\n![](images/a.jpg)\n\n![](images/b.jpg)"
        document, refs = whole_anchor.document_of_with_images(block, 4)
        self.assertEqual(document.get("options") or [], [])
        self.assertEqual(refs, {})


class StemImageTest(unittest.TestCase):
    """B-001 第 2 题：MinerU 题干里同时回了韦恩图与右侧水印，只挂韦恩图。"""

    VENN = "images/3fc89cd040487e2357b1b0e960bf252138348cb23e7e9f872e115eb65c2453ca.jpg"
    WATERMARK = "images/5ed5266bd56f5380694a21e87260caf96de28699482c357d4aaf64059cb99bb1.jpg"
    VENN_PNG = b"\x89PNG\r\n\x1a\nvenn-figure"
    WATERMARK_PNG = b"\x89PNG\r\n\x1a\nwatermark-figure"
    # 与批次 route_json.whole_markdown 里第 2 题原块逐字一致（含两张图的位置）。
    BLOCK = (
        r"2. 已知全集 $U = \mathbf{R}$ ，集合 $A = \{x \mid x \geq 5 \text{ 或 } x \leq 0\}$ ， "
        r"$B = \{x \mid x > 2 \text{ 或 } x \notin -2\}$ ，则图中阴影部分表示的集合为（）"
        "\n\n![](%s)\n\n![](%s)\n\n"
        r"A. $(-2,0]$ B. $(2,5)$ C. $[-2,0] \cup (2,5)$ D. $(-2,0] \cup (2,5)$"
        % (VENN, WATERMARK))

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _blacklist(self, *raws: bytes) -> None:
        rows = []
        for raw in raws:
            rows.append('[images."%s"]\nadded_at = "2026-12-13T00:00:00+08:00"\n'
                        'uri = "/static/pending/watermark.png"\nnote = "水印"\n'
                        % hashlib.sha256(raw).hexdigest())
        (self.root / "image_blacklist.toml").write_text(
            "\n".join(rows), encoding="utf-8")

    def _layout(self) -> list[dict]:
        # 韦恩图在正文左侧，水印在页面右缘（中心 x≈0.91）。
        return [
            {"path": self.VENN, "page_idx": 0, "bbox": [0.05, 0.32, 0.45, 0.66]},
            {"path": self.WATERMARK, "page_idx": 0, "bbox": [0.86, 0.40, 0.96, 0.60]},
        ]

    def test_01_default_mode_still_returns_two_tuple_and_strips_stem_images(self) -> None:
        document, refs = whole_anchor.document_of_with_images(self.BLOCK, 2)
        self.assertEqual(refs, {})
        self.assertNotIn("@@JZOIMG", document["stem"])
        self.assertNotIn("images/", document["stem"])

    def test_02_include_stem_keeps_placeholders_and_refs(self) -> None:
        document, refs, stem_refs = whole_anchor.document_of_with_images(
            self.BLOCK, 2, include_stem=True)
        self.assertEqual(refs, {})
        self.assertEqual([option["key"] for option in document["options"]],
                         ["A", "B", "C", "D"])
        self.assertEqual([stem_refs[index] for index in sorted(stem_refs)],
                         [self.VENN, self.WATERMARK])
        self.assertIn("@@JZOIMG0@@", document["stem"])
        self.assertIn("@@JZOIMG1@@", document["stem"])

    def test_03_layout_attaches_venn_only_and_skips_right_margin_watermark(self) -> None:
        document, _refs, stem_refs = whole_anchor.document_of_with_images(
            self.BLOCK, 2, include_stem=True)
        assets = whole_anchor.attach_stem_images(
            document, stem_refs,
            {self.VENN: self.VENN_PNG, self.WATERMARK: self.WATERMARK_PNG},
            layout=self._layout(), page_no=1, blacklist_root=self.root)
        self.assertEqual(len(assets), 1)
        image = document["images"][0]
        self.assertEqual(image["role"], "stem")
        self.assertEqual(image["id"], assets[0]["id"])
        self.assertTrue(image["id"].startswith("img_fig_"),
                        "题干图 id 要以 img_fig_ 开头，前端才不会在顶部重复显示")
        self.assertEqual(document["stem"].count("![](asset://"), 1)
        self.assertIn("![](asset://%s)" % image["id"], document["stem"])
        self.assertNotIn("@@JZOIMG", document["stem"])
        self.assertNotIn("watermark", document["stem"])

    def test_04_without_layout_keeps_all_non_watermark_images(self) -> None:
        document, _refs, stem_refs = whole_anchor.document_of_with_images(
            self.BLOCK, 2, include_stem=True)
        assets = whole_anchor.attach_stem_images(
            document, stem_refs,
            {self.VENN: self.VENN_PNG, self.WATERMARK: self.WATERMARK_PNG},
            blacklist_root=self.root)
        self.assertEqual(len(assets), 2, "没有版面清单时不能再只挂第一张")
        self.assertEqual([row["id"] for row in document["images"]],
                         [asset["id"] for asset in assets])
        self.assertNotIn("@@JZOIMG", document["stem"])

    def test_05_blacklisted_watermark_is_not_attached(self) -> None:
        self._blacklist(self.WATERMARK_PNG)
        document, _refs, stem_refs = whole_anchor.document_of_with_images(
            self.BLOCK, 2, include_stem=True)
        assets = whole_anchor.attach_stem_images(
            document, stem_refs,
            {self.VENN: self.VENN_PNG, self.WATERMARK: self.WATERMARK_PNG},
            blacklist_root=self.root)
        self.assertEqual(len(assets), 1)
        self.assertEqual(len(document["images"]), 1)
        self.assertEqual(document["images"][0]["role"], "stem")
        self.assertNotIn("@@JZOIMG", document["stem"])

    def test_06_all_candidates_blacklisted_leaves_no_placeholder(self) -> None:
        self._blacklist(self.VENN_PNG, self.WATERMARK_PNG)
        document, _refs, stem_refs = whole_anchor.document_of_with_images(
            self.BLOCK, 2, include_stem=True)
        assets = whole_anchor.attach_stem_images(
            document, stem_refs,
            {self.VENN: self.VENN_PNG, self.WATERMARK: self.WATERMARK_PNG},
            blacklist_root=self.root)
        self.assertEqual(assets, [])
        self.assertEqual(document.get("images") or [], [])
        self.assertNotIn("@@JZOIMG", document["stem"])

    def test_07_partial_layout_still_skips_margin_watermark(self) -> None:
        # 清单只覆盖水印、没覆盖韦恩图：水印按页边排除，韦恩图仍保留。
        document, _refs, stem_refs = whole_anchor.document_of_with_images(
            self.BLOCK, 2, include_stem=True)
        assets = whole_anchor.attach_stem_images(
            document, stem_refs,
            {self.VENN: self.VENN_PNG, self.WATERMARK: self.WATERMARK_PNG},
            layout=[{"path": self.WATERMARK, "page_idx": 0,
                     "bbox": [0.86, 0.40, 0.96, 0.60]}],
            page_no=1, blacklist_root=self.root)
        self.assertEqual(len(assets), 1)
        self.assertEqual(document["images"][0]["id"], assets[0]["id"])
        self.assertNotIn("@@JZOIMG", document["stem"])

    def test_08_light_gray_watermark_is_detected_without_layout(self) -> None:
        from PIL import Image, ImageDraw
        import io

        watermark = Image.new("RGB", (120, 120), (255, 255, 255))
        ImageDraw.Draw(watermark).rectangle((30, 40, 90, 60), fill=(205, 205, 205))
        buffer = io.BytesIO()
        watermark.save(buffer, format="PNG")
        raw = buffer.getvalue()
        self.assertTrue(whole_anchor._looks_like_watermark(raw))
        document, _refs, stem_refs = whole_anchor.document_of_with_images(
            self.BLOCK, 2, include_stem=True)
        assets = whole_anchor.attach_stem_images(
            document, stem_refs,
            {self.VENN: self.VENN_PNG, self.WATERMARK: raw},
            blacklist_root=self.root)
        self.assertEqual(len(assets), 1)
        self.assertEqual(document["images"][0]["uri"], "")
        self.assertNotIn("watermark", document["stem"])

    def test_09_page_no_one_does_not_kill_layout_image_from_other_page(self) -> None:
        """历史 page_no=1 不能再把第 8 页的题干图过滤掉。"""
        record = {"path": self.VENN, "page_idx": 7,
                  "bbox": [0.05, 0.32, 0.45, 0.66]}
        self.assertTrue(whole_anchor._stem_page_ok(record, 1))
        self.assertFalse(whole_anchor._stem_page_ok(record, 2))


class SolutionImageTest(unittest.TestCase):
    """解析里的 Markdown 图片：能取到字节就挂资产，取不到就留引用给渲染层占位。"""

    PNG = b"\x89PNG\r\n\x1a\n" + b"solution-image"
    REF = "images/solution.jpg"

    def _document(self) -> dict:
        return {"source": {"question_no": "4"},
                "solution": "![](%s)由函数的奇偶性，可排除 $B$；" % self.REF,
                "images": []}

    def test_01_solution_image_becomes_asset_placeholder(self) -> None:
        document = self._document()
        assets = whole_anchor.attach_solution_images(document, {self.REF: self.PNG})
        self.assertEqual(document["solution"],
                         "![](asset://img_sol_4_0)由函数的奇偶性，可排除 $B$；")
        self.assertEqual(document["images"],
                         [{"id": "img_sol_4_0", "role": "solution", "uri": ""}])
        self.assertEqual(len(assets), 1)
        self.assertTrue(assets[0]["data_url"].startswith("data:image/png;base64,"))

    def test_02_missing_bytes_for_relative_ref_are_dropped(self) -> None:
        """结果包里取不到字节的相对引用（如 MinerU 文末凭空多写的图）直接摘掉，
        不给前端留下「配图未落盘」占位。"""
        document = self._document()
        self.assertEqual(whole_anchor.attach_solution_images(document, {}), [])
        self.assertNotIn(self.REF, document["solution"])
        self.assertNotIn("![](", document["solution"])
        self.assertIn("由函数的奇偶性", document["solution"])
        self.assertEqual(document["images"], [])

    def test_02b_missing_bytes_report_explicit_warning(self) -> None:
        document = self._document()
        warnings: list[str] = []
        whole_anchor.attach_solution_images(document, {}, warnings=warnings)
        self.assertTrue(any("解析配图" in note and self.REF in note
                            for note in warnings), warnings)
        self.assertNotIn(self.REF, document["solution"])

    def test_03_already_addressed_refs_are_not_rewritten(self) -> None:
        document = {"solution": "![](/static/pending/pimg_1.png)与"
                                "![](asset://img_sol_4_0)",
                    "images": []}
        self.assertEqual(whole_anchor.attach_solution_images(
            document, {"/static/pending/pimg_1.png": self.PNG}), [])
        self.assertEqual(document["solution"],
                         "![](/static/pending/pimg_1.png)与![](asset://img_sol_4_0)")


class StashTest(unittest.TestCase):
    """暂存原文：按题号精确取块；换了原卷就不认旧卷文。"""

    def test_stash_round_trip_and_blocks(self) -> None:
        route: dict = {}
        numbers = whole_text.stash(route, _markdown(Q15_BLOCK,
                                                    "16. 已知 $a>0$，$b>0$."))
        self.assertEqual(numbers, [15, 16])
        self.assertEqual(route["markdown_questions"], [15, 16])
        blocks, _notes = whole_text.resolve(route, "B-900", [15, 16, 17])
        self.assertEqual(sorted(blocks), [15, 16])
        self.assertIn("（2）", blocks[15])

    def test_number_mismatch_is_not_paired(self) -> None:
        route: dict = {}
        whole_text.stash(route, _markdown(Q15_BLOCK))
        blocks, _notes = whole_text.resolve(route, "B-900", [16])
        # 取块是按题号精确查表：本地只有第 16 题时，第 15 题的块一个字段都不许借给它。
        self.assertIsNone(blocks.get(16))
        self.assertIn(15, blocks)

    def test_changed_source_sha_ignores_stale_stash(self) -> None:
        route = {"source_sha256": "new"}
        whole_text.stash(route, _markdown(Q15_BLOCK), sha="old")
        self.assertEqual(whole_text.stashed(route), "")

    def test_empty_markdown_does_not_clear_existing_stash(self) -> None:
        route: dict = {}
        whole_text.stash(route, _markdown(Q15_BLOCK))
        whole_text.stash(route, "   ")
        self.assertTrue(route[whole_text.STASH_KEY].startswith("15."))


class WholePriorityTest(unittest.IsolatedAsyncioTestCase):
    """题干优先取整卷文本；缺块才退回裁图，并记来源。"""

    def _binding(self) -> SimpleNamespace:
        return SimpleNamespace(is_configured=True)

    async def test_whole_text_wins_and_crop_never_called(self) -> None:
        route: dict = {}
        whole_text.stash(route, _markdown(Q15_BLOCK))
        captured: dict = {}

        def save_back(item, document, batch_id, origin, failure=None) -> bool:
            captured["document"] = document
            captured["origin"] = origin
            return True

        with mock.patch.object(recognize_ai.ai_center, "resolve_task",
                               return_value=self._binding()), \
                mock.patch.object(recognize_shared, "save_back", side_effect=save_back), \
                mock.patch.object(whole_anchor, "document_of",
                                  wraps=whole_anchor.document_of) as parsed, \
                mock.patch.object(recognize_ai.ai_recognize, "recognize") as vision:
            outcome = await recognize_ai.run("B-900", [_item("15")], scope="all",
                                             route=route)
        self.assertTrue(outcome["ok"])
        self.assertEqual(outcome["filled"], 1)
        self.assertEqual(captured["origin"], "ingest.whole_text")
        self.assertIn("（2）", captured["document"]["stem"])
        vision.assert_not_called()
        parsed.assert_called_once()
        # 裁图只作对照图：本地图原样留着。
        self.assertTrue(captured["document"]["images"], "整卷回填不许把本地对照图丢掉")
        self.assertEqual(route["stem_sources"], {"15": "whole"})
        self.assertEqual(route["whole_text"]["whole"], 1)
        self.assertEqual(route["whole_text"]["fallback"], 0)

    async def test_missing_block_falls_back_to_crop_with_marker(self) -> None:
        route: dict = {}
        whole_text.stash(route, _markdown("16. 已知 $a>0$，$b>0$."))
        captured: dict = {}

        def save_back(item, document, batch_id, origin, failure=None) -> bool:
            captured["origin"] = origin
            captured["document"] = document
            return True

        question = {"type": "solution", "stem": "裁图认出来的第 15 题",
                    "options": [], "answer": "", "solution": ""}
        with mock.patch.object(recognize_ai.ai_center, "resolve_task",
                               return_value=self._binding()), \
                mock.patch.object(recognize_shared, "save_back", side_effect=save_back), \
                mock.patch.object(recognize_shared, "first_image_uri",
                                  return_value="/static/pending/pimg_15.png"), \
                mock.patch.object(recognize_ai.ai_recognize, "recognize",
                                  new=mock.AsyncMock(return_value={
                                      "ok": True, "question": question})):
            outcome = await recognize_ai.run("B-900", [_item("15")], scope="all",
                                             route=route)
        self.assertTrue(outcome["ok"])
        self.assertEqual(captured["origin"], "ingest.ai_fill")
        self.assertEqual(route["stem_sources"], {"15": "crop"})
        self.assertEqual(route["whole_text"]["fallback"], 1)
        steps = [entry.get("step") for entry in route.get("failures") or []]
        self.assertIn(whole_text.NOTE_STEP, steps)
        reason = next(entry["reason"] for entry in route["failures"]
                      if entry.get("step") == whole_text.NOTE_STEP)
        self.assertIn("第 15 题", reason)

    async def test_whole_text_works_without_ocr_binding(self) -> None:
        route: dict = {}
        whole_text.stash(route, _markdown(Q15_BLOCK))
        captured: dict = {}

        def save_back(item, document, batch_id, origin, failure=None) -> bool:
            captured["origin"] = origin
            return True

        with mock.patch.object(recognize_ai.ai_center, "resolve_task",
                               return_value=SimpleNamespace(is_configured=False)), \
                mock.patch.object(recognize_shared, "save_back", side_effect=save_back), \
                mock.patch.object(recognize_ai.ai_recognize, "recognize") as vision:
            outcome = await recognize_ai.run("B-900", [_item("15")], scope="all",
                                             route=route)
        self.assertTrue(outcome["ok"], "整卷文本能盖住时，没指派 OCR 也该回填成功")
        self.assertEqual(captured["origin"], "ingest.whole_text")
        vision.assert_not_called()

    async def test_no_ocr_binding_and_no_whole_text_reports_clearly(self) -> None:
        with mock.patch.object(recognize_ai.ai_center, "resolve_task",
                               return_value=SimpleNamespace(is_configured=False)), \
                mock.patch.object(recognize_ai.ai_recognize, "recognize") as vision:
            outcome = await recognize_ai.run("B-900", [_item("15")], scope="all",
                                             route={})
        self.assertFalse(outcome["ok"])
        self.assertIn("还没指派可用模型", outcome["detail"])
        vision.assert_not_called()

    async def test_no_stash_keeps_crop_only_and_writes_nothing(self) -> None:
        route: dict = {}
        question = {"type": "solution", "stem": "裁图题干", "options": [],
                    "answer": "", "solution": ""}
        with mock.patch.object(recognize_ai.ai_center, "resolve_task",
                               return_value=self._binding()), \
                mock.patch.object(recognize_shared, "save_back", return_value=True), \
                mock.patch.object(recognize_shared, "first_image_uri",
                                  return_value="/static/pending/a.png"), \
                mock.patch.object(recognize_ai.ai_recognize, "recognize",
                                  new=mock.AsyncMock(return_value={
                                      "ok": True, "question": question})):
            outcome = await recognize_ai.run("B-900", [_item("15")], scope="all",
                                             route=route)
        self.assertTrue(outcome["ok"])
        self.assertEqual(outcome["whole_text"], {})
        self.assertNotIn("stem_sources", route)
        self.assertNotIn("failures", route)


class WholeRunStashTest(unittest.IsolatedAsyncioTestCase):
    """正式整卷回填：原文留在 route 上，重切后还能按题号回填。"""

    async def test_whole_run_stashes_markdown_and_marks_source(self) -> None:
        route: dict = {"source_sha256": "abc"}
        markdown = _markdown(Q15_BLOCK, "16. 已知 $a>0$，$b>0$.")
        saved: list[str] = []

        def save(item, _document, _batch_id, origin, _failure=None, **_kwargs) -> bool:
            saved.append(origin)
            return True

        with mock.patch.object(mineru_extract, "extract_batch",
                               return_value=[{"ok": True, "markdown": markdown}]), \
                mock.patch.object(mineru_whole.ai_backfill, "mode",
                                  return_value="rule"), \
                mock.patch.object(recognize_shared, "save_back", side_effect=save):
            result = await mineru_whole._run_whole(
                "B-900", [_item("15"), _item("16")], [0, 1], _binding(),
                route, None, {"ok": True, "name": "原卷.pdf",
                              "data": b"%PDF", "pages": 3})
        self.assertTrue(result["ok"])
        self.assertEqual(route[whole_text.STASH_KEY], markdown)
        self.assertEqual(route[whole_text.SHA_KEY],
                         hashlib.sha256(b"%PDF").hexdigest(), "暂存要跟原卷字节的 sha 绑在一起")
        self.assertEqual(route["markdown_questions"], [15, 16])
        self.assertEqual(route["stem_sources"], {"15": "whole", "16": "whole"})
        self.assertEqual(saved, ["ingest.mineru", "ingest.mineru"])


class SettleEmptyStashTest(unittest.IsolatedAsyncioTestCase):
    """本地没切出占位：结果不落池，但原文必须留下（B-003 就丢在这一步）。"""

    async def test_empty_settle_keeps_markdown_for_later(self) -> None:
        markdown = _markdown(Q15_BLOCK, "16. 已知 $a>0$.")
        handle = SimpleNamespace(
            settle=mock.AsyncMock(return_value={"ok": True, "markdown": markdown}))
        route: dict = {"source_sha256": "abc"}
        await whole_prefetch.settle_empty(handle, route)
        self.assertEqual(route[whole_text.STASH_KEY], markdown)
        self.assertEqual(route["markdown_questions"], [15, 16])
        note = next(entry for entry in route["failures"]
                    if entry["step"] == mineru_whole.MISSING_STEP)
        self.assertEqual(note["severity"], "warn")
        self.assertIn("已暂存", note["reason"])


class ClientPayloadTest(unittest.TestCase):
    """整卷原文留库不留包：卡片与题目接口不能把几十万字发给浏览器。"""

    def test_route_for_client_drops_only_the_markdown(self) -> None:
        from app.core.pending.batch import batches

        route = {"whole_markdown": "15. " + "x" * 5000,
                 "markdown_questions": [15], "note": "整卷已回"}
        client = batches._route_for_client(route)
        self.assertNotIn("whole_markdown", client)
        self.assertEqual(client["markdown_questions"], [15])
        self.assertEqual(client["note"], "整卷已回")
        self.assertIn("whole_markdown", route, "减负只改出口，不许动库里那份")


class SaveRouteStickyTest(unittest.TestCase):
    """重切会用全新快照重写 route：整卷原文与来源标记必须被保全。"""

    def test_snapshot_without_stash_keeps_stored_markdown(self) -> None:
        stored = {"whole_markdown": _markdown(Q15_BLOCK),
                  "whole_markdown_sha": "abc",
                  "stem_sources": {"15": "whole"},
                  "failures": [{"step": "识别·MinerU（整卷）"}]}
        written: dict = {}

        service = SimpleNamespace(read_batch_route=lambda _batch: dict(stored),
                                  set_batch_route=lambda _batch, route: written.update(route))
        snapshot = {"note": "重切完成", "phase": "done"}
        ingest_route.save_route(service, "B-003", snapshot)
        self.assertIn("whole_markdown", written)
        self.assertEqual(written["stem_sources"], {"15": "whole"})
        self.assertEqual(written["failures"], stored["failures"])

    def test_new_snapshot_markdown_wins_over_stored(self) -> None:
        stored = {"whole_markdown": "15. 旧卷"}
        written: dict = {}

        service = SimpleNamespace(read_batch_route=lambda _batch: dict(stored),
                                  set_batch_route=lambda _batch, route: written.update(route))
        ingest_route.save_route(service, "B-003",
                                {"whole_markdown": "15. 新卷", "note": "重新解析"})
        self.assertEqual(written["whole_markdown"], "15. 新卷")


if __name__ == "__main__":
    unittest.main()
