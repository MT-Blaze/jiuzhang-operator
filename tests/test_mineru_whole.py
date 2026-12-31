"""整卷送 MinerU（2.27.9 卡）：原卷 PDF 一次送、Markdown 按题号回填、回退单题批送。

全用假传输层与假批次库：extract_batch 只回构造好的 Markdown，绝不真调云端；
decide 的页数桩在子进程取数口（page_pdf.pdf_page_count）上，批库只给
source_backup，不碰真实 data/。
运行：``.venv/Scripts/python.exe -m unittest tests.test_mineru_whole``
"""

from __future__ import annotations

try:  # 录题后端已迁入插件：把模块名挂回历史路径供断言复用
    from tests import editor_v2_support  # noqa: F401
except ModuleNotFoundError:  # 直接按脚本路径运行时补一次仓库根
    import sys as _sys, pathlib as _path
    _sys.path.insert(0, str(_path.Path(__file__).resolve().parents[1]))
    from tests import editor_v2_support  # noqa: F401

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import mock

from app.core.ingest.recognize import (mineru, mineru_download, mineru_extract,
                                       mineru_whole, pdf_question_text,
                                       router as recognize_router, whole_anchor)
from app.core.ingest.recognize import shared as recognize_shared
from app.core.pending import assets, db as pending_db
from app.core.pending.batch import batches
from tests.test_ai_backfill import _extraction_result, _parse_numbers


def _binding() -> SimpleNamespace:
    return SimpleNamespace(base_url="https://mineru.test", api_key="k", model="mineru")


def _item(question_no: int, page_no: int = 1) -> dict:
    return {"id": "p%d" % question_no, "page_no": page_no,
            "question": {"stem": "本地题干", "source": {"question_no": str(question_no)}}}


class SplitMarkdownTest(unittest.TestCase):
    """题号行写法、答案区截断、同号续写、块内公式与选项不拆。"""

    def test_numbered_heading_shapes(self) -> None:
        text = ("# 1. 第一题\n题干\n第2题 第二题\n3、第三\n4．第四\n5：第五\n")
        blocks = mineru_whole.split_markdown(text)
        self.assertEqual([number for number, _body in blocks], [1, 2, 3, 4, 5])
        self.assertTrue(blocks[0][1].startswith("1."), "行首 Markdown 井号要剥掉")

    def test_answer_heading_truncates(self) -> None:
        text = "1. 甲\n2. 乙\n## 参考答案\n1. A\n2. B\n"
        blocks = mineru_whole.split_markdown(text)
        self.assertEqual([number for number, _body in blocks], [1, 2])
        self.assertNotIn("参考答案", blocks[-1][1])
        self.assertNotIn("1. A", blocks[-1][1])

    def test_repeated_section_title_stops_at_answer_area(self) -> None:
        text = ("## 一、单选题\n1. 甲\n2. 乙\n3. 丙\n"
                "## 一、单选题\n1-4 BBDA 5-8 DCCA\n## 四、解答题\n解答过程\n")
        blocks = mineru_whole.split_markdown(text)
        self.assertEqual([number for number, _body in blocks], [1, 2, 3])
        self.assertNotIn("BBDA", blocks[-1][1])
        self.assertNotIn("四、解答题", blocks[-1][1])

    def test_answer_booklet_title_stops_even_when_long(self) -> None:
        """B-010 第 22 题：答案册卷首长标题不许并进上一题尾巴。"""
        title = ("# 黑龙江省实验中学 2022-2023 学年度高一学年上学期期中考试"
                 "数学学科试题答案")
        blocks = mineru_whole.split_markdown("1. 甲\n题干\n22. 乙\n(1) 过程\n" + title)
        self.assertEqual([number for number, _body in blocks], [1, 22])
        self.assertNotIn("黑龙江省实验中学", blocks[-1][1])

    def test_numbered_heading_ending_with_answer_is_not_a_title(self) -> None:
        blocks = mineru_whole.split_markdown("# 1. 求函数的答案\n题干\n2. 乙\n")
        self.assertEqual([number for number, _body in blocks], [1, 2])

    def test_answer_key_line_stops_without_heading(self) -> None:
        text = ("1. 甲\n题干\n2. 乙\n"
                "1-4 BBDA 5-8 DCCA\n## 四、解答题\n解答过程\n")
        blocks = mineru_whole.split_markdown(text)
        self.assertEqual([number for number, _body in blocks], [1, 2])
        self.assertNotIn("BBDA", blocks[-1][1])
        self.assertNotIn("解答过程", blocks[-1][1])

    def test_bare_answer_heading_truncates(self) -> None:
        blocks = mineru_whole.split_markdown("1. 甲\n答案\n1. A\n")
        self.assertEqual([number for number, _body in blocks], [1])
        self.assertNotIn("答案", blocks[0][1])
        self.assertNotIn("1. A", blocks[0][1])

    def test_full_width_answer_key_line_also_stops(self) -> None:
        blocks = mineru_whole.split_markdown("1. 甲\n１－４　ＢＢＤＡ\n")
        self.assertEqual([number for number, _body in blocks], [1])
        self.assertNotIn("ＢＢＤＡ", blocks[0][1])

    def test_first_section_title_before_q1_is_not_truncation(self) -> None:
        text = "## 一、单选题\n1. 甲\n"
        blocks = mineru_whole.split_markdown(text)
        self.assertEqual([number for number, _body in blocks], [1])
        self.assertIn("甲", blocks[0][1])

    def test_formula_and_options_stay_inside_block(self) -> None:
        text = ("1. 求值\n$$a+b$$\nA. 1\nB. 2\n"
                "2. 解方程 $x=1$\n（1）小问一\n（2）小问二\n")
        blocks = mineru_whole.split_markdown(text)
        self.assertEqual(len(blocks), 2)
        self.assertIn("$$a+b$$", blocks[0][1])
        self.assertIn("A. 1", blocks[0][1])
        self.assertIn("（2）小问二", blocks[1][1])

    def test_repeated_number_continues_previous_block(self) -> None:
        blocks = mineru_whole.split_markdown("1. 甲\n2. 乙\n2. 乙续\n")
        self.assertEqual([number for number, _body in blocks], [1, 2])
        self.assertIn("乙续", blocks[1][1])

    def test_text_before_first_heading_is_dropped(self) -> None:
        blocks = mineru_whole.split_markdown("页眉说明\n1. 甲\n")
        self.assertEqual([number for number, _body in blocks], [1])
        self.assertNotIn("页眉", blocks[0][1])

    def test_section_titles_track_kind_without_entering_stem(self) -> None:
        text = ("## 一、单项选择题：本大题共2小题，每小题5分\n1. 甲\n2. 乙\n"
                "## 二、多项选择题：本大题共1小题\n3. 丙\n"
                "## 三、填空题：本题共1小题\n4. 丁\n"
                "## 四、解答题：本大题共1小题\n5. 戊\n"
                "## 五、证明题：本大题共1小题\n6. 己\n")
        parsed, _tail = mineru_whole.split_with_tail_kinds(text)
        self.assertEqual([(number, kind) for number, _text, kind in parsed],
                         [(1, "single_choice"), (2, "single_choice"),
                          (3, "multiple_choice"), (4, "fill_blank"),
                          (5, "solution"), (6, "proof")])
        self.assertNotIn("单项选择题", parsed[0][1])
        self.assertNotIn("多项选择题", parsed[2][1])

    def test_short_section_variants_and_full_width_spaces(self) -> None:
        text = ("## 一、单项选择：本大题共1小题\n1. 甲\n"
                "\u3000二、多项选择：本大题共1小题\n2. 乙\n"
                "五、证明：本题共1小题\n3. 丙\n")
        parsed, _tail = mineru_whole.split_with_tail_kinds(text)
        self.assertEqual([kind for _number, _text, kind in parsed],
                         ["single_choice", "multiple_choice", "proof"])

    def test_inline_option_labels_are_split_inside_option_region(self) -> None:
        block = ("11. 已知函数，下列说法正确的是（ ）\n"
                 "A. $0<m<2$\n"
                 "B. $x_1+x_2=x_1x_2$ C. $x_3+x_4=8$ D. 最小值为 $1$\n")
        document, _refs = whole_anchor.document_of_with_images(
            block, 11, "multiple_choice")
        self.assertEqual([option["key"] for option in document["options"]],
                         ["A", "B", "C", "D"])
        self.assertEqual(document["type"], "multiple_choice")
        self.assertIn("x_{3}+x_{4}=8", document["options"][2]["content"])

    def test_inline_letters_inside_formula_are_not_split(self) -> None:
        block = ("1. 已知 $A B=C$，下列说法正确的是（ ）\n"
                 "A. $A$\nB. $B$\nC. $C$\nD. $D$\n")
        document, _refs = whole_anchor.document_of_with_images(block, 1)
        self.assertEqual([option["key"] for option in document["options"]],
                         ["A", "B", "C", "D"])

    def test_q11_lowercase_variable_list_is_not_split_as_options(self) -> None:
        """B-093 第 11 题：其中 a、b、c、S 为三角形的三边和面积，不是选项链。"""
        block = (
            "11. 南宋数学家秦九韶在《数书九章》中提出“三斜求积术”，"
            "可用公式 $S=\\sqrt{\\frac{1}{4}\\left[c^{2}a^{2}-\\left(\\frac{c^{2}+a^{2}-b^{2}}{2}\\right)^{2}\\right]}$"
            "（其中 a、b、c、S 为三角形的三边和面积）表示．在 $\\triangle ABC$ 中，"
            "a、b、c 分别为角 A、B、C 所对的边，则下列命题正确的是（）\n"
            "A. $\\triangle ABC$ 面积的最大值是 $\\frac{9}{4}\\sqrt{3}$ "
            "B. $c = \\sqrt{3}a$ C. $b = \\sqrt{3}c$ "
            "D. $\\triangle ABC$ 面积的最大值是 $\\sqrt{3}$\n"
        )
        document, _refs = whole_anchor.document_of_with_images(
            block, 11, "multiple_choice")
        self.assertIn("为三角形的三边和面积", document["stem"])
        self.assertIn("分别为角", document["stem"])
        self.assertIn("所对的边", document["stem"])
        self.assertNotIn("$A$.$B$", document["stem"])
        self.assertEqual([option["key"] for option in document["options"]],
                         ["A", "B", "C", "D"])
        self.assertEqual(len(document["options"]), 4)

    def test_b093_instruction_area_and_repeated_cover_are_stripped(self) -> None:
        """B-093 模式：考生注意 + 1.–4. 说明不算题号；答案区前重复卷头剥离。"""
        markdown = (
            "# 牡丹江二中 2023—2024 学年度第二学期高一学年期末考试\n\n"
            "# 数学\n\n"
            "考生注意：\n\n"
            "1.本试卷满分 150 分，考试时间 120 分钟.\n\n"
            "2.答题前，考生务必用直径0.5毫米黑色墨水签字笔将密封线内项目填写清楚.\n\n"
            "3.考生作答时，请将答案答在答题卡上.\n\n"
            "4.本卷命题范围：必修第二册、空间向量与立体几何.\n\n"
            "## 一、选择题：本题共2小题，每小题5分\n\n"
            "1. 若复数 $\\frac{2-m\\mathrm{i}}{\\mathrm{i}}+5-\\mathrm{i}$ 为纯虚数，则 $m=$ （ ）A.5 B.-5 C.3 D.-3\n\n"
            "2. 在 $\\triangle ABC$ 中，则 $AC$ 的长为（）\nA. 1\nB. $\\sqrt{2}$\n\n"
            "## 四、解答题：本大题共1小题\n\n"
            "3. 如图，正三棱柱的所有棱长都为 2.\n（1）求证：结论成立；\n\n"
            "# 牡丹江二中 2023—2024 学年度第二学期高一学年期末考试\n\n"
            "# 数学\n\n"
            "考生注意：\n\n"
            "1.本试卷满分 150 分，考试时间 120 分钟.\n\n"
            "2.答题前，考生务必用黑色签字笔填写清楚.\n\n"
            "## 一、选择题：本题共2小题\n\n"
            "1. 若复数…【答案】A\n\n"
            "2. 在 $\\triangle ABC$ 中…【答案】D\n\n"
            "## 四、解答题\n\n"
            "3. 如图…【答案】（1）证明见解析\n"
        )
        parsed, tail = mineru_whole.split_with_tail_kinds(markdown)
        self.assertEqual([number for number, _text, _kind in parsed], [1, 2, 3])
        self.assertEqual([kind for _number, _text, kind in parsed],
                         ["single_choice", "single_choice", "solution"])
        self.assertNotIn("考生注意", parsed[0][1])
        self.assertNotIn("本试卷满分", parsed[0][1])
        self.assertNotIn("牡丹江二中", parsed[-1][1])
        self.assertNotIn("# 数学", parsed[-1][1])
        self.assertNotIn("考生注意", parsed[-1][1])
        self.assertNotIn("本卷命题范围", parsed[-1][1])
        self.assertIn("（1）求证：结论成立", parsed[-1][1])
        self.assertTrue(tail.startswith("## 一、选择题"), tail[:80])

    def test_guards_skip_kaosheng_zhuyi_instruction_area(self) -> None:
        from app.core.ingest.recognize import guards

        lines = [
            {"text": "考生注意："},
            {"text": "1.本试卷满分 150 分."},
            {"text": "2.答题前，考生务必将密封线内项目填写清楚."},
            {"text": "一、单项选择题"},
            {"text": "1. 已知 $a=1$."},
        ]
        starts, heads, _bad = guards._line_evidence({1: lines}, 1)
        self.assertEqual(starts, [1])
        self.assertEqual(heads, [1])


class DecideTest(unittest.TestCase):
    """整卷条件：PDF、页数 ≤200（MinerU 单文件上限）、副本读得出；其余回退单题批送。"""

    def _decide(self, path: Path, pages: int, backup: str = "原卷.pdf") -> dict:
        # 页数现在由子进程数（PDFium 不再进主进程）：桩打在 decide_pdf 的取数口上。
        with mock.patch.object(pending_db, "connect", return_value=mock.MagicMock()), \
                mock.patch.object(batches, "batch_row",
                                  return_value={"source_backup": backup}), \
                mock.patch.object(assets, "backup_paths", return_value=[path]), \
                mock.patch.object(mineru_whole.page_pdf, "pdf_page_count",
                                  return_value=(pages, "")):
            return mineru_whole.decide("B-001")

    def test_pdf_within_limit_is_whole_ok(self) -> None:
        with TemporaryDirectory() as folder:
            path = Path(folder) / "原卷.pdf"
            path.write_bytes(b"%PDF-1.7 body")
            decision = self._decide(path, 7)
        self.assertTrue(decision["ok"])
        self.assertEqual(decision["pages"], 7)
        self.assertEqual(decision["data"], b"%PDF-1.7 body")
        self.assertEqual(decision["name"], "原卷.pdf")

    def test_110_page_pdf_is_whole_ok(self) -> None:
        """110 页计算训练书：在 MinerU 单文件 200 页上限内，整本一次送，不再截成 40 页。"""
        with TemporaryDirectory() as folder:
            path = Path(folder) / "原卷.pdf"
            path.write_bytes(b"%PDF-1.7 body")
            decision = self._decide(path, 110)
        self.assertTrue(decision["ok"])
        self.assertFalse(decision["chunked"])
        self.assertEqual(decision["pages"], 110)

    def test_over_200_pages_marks_chunked_ok(self) -> None:
        """超过 200 页不再回退单题批送：照走整卷通道，标记拆块并行送、回包拼接。"""
        with TemporaryDirectory() as folder:
            path = Path(folder) / "原卷.pdf"
            path.write_bytes(b"%PDF")
            decision = self._decide(path, 201)
        self.assertTrue(decision["ok"])
        self.assertTrue(decision["chunked"])
        self.assertEqual(decision["pages"], 201)

    def test_over_200mb_marks_chunked_ok(self) -> None:
        with mock.patch.object(mineru_whole, "MAX_WHOLE_BYTES", 16), \
                mock.patch.object(mineru_whole.page_pdf, "pdf_page_count",
                                  return_value=(5, "")):
            decision = mineru_whole.decide_pdf("大卷.pdf", b"%PDF-1.7 0123456789")
        self.assertTrue(decision["ok"])
        self.assertTrue(decision["chunked"])

    def test_non_pdf_or_missing_copy_falls_back(self) -> None:
        with TemporaryDirectory() as folder:
            path = Path(folder) / "原卷.docx"
            path.write_bytes(b"PK")
            decision = self._decide(path, 7, backup="原卷.docx")
        self.assertFalse(decision["ok"])
        self.assertIn("没有原卷 PDF 副本", decision["reason"])


class MappingTest(unittest.IsolatedAsyncioTestCase):
    """X 驱动：云端认出的每个题号都建题；本地缺图只记统计，不再打旧提示标记。"""

    async def test_markdown_numbers_create_missing_local_question(self) -> None:
        route: dict = {}
        items = [_item(1), _item(2), _item(3)]
        saved: list[str] = []
        documents: dict[str, dict] = {}
        markdown = "1. 甲\n2. 乙\n4. 丁\n"

        def build(block, number, _section="", **_kwargs):
            return {"stem": block, "source": {"question_no": str(number)}}, {}, {}

        def save(item, _document, _batch_id, _origin, _failure=None, **_kwargs) -> bool:
            number = str((_document.get("source") or {}).get("question_no") or "")
            saved.append(item.get("id") or ("new:" + number))
            documents[number] = _document
            return True

        with mock.patch.object(mineru_extract, "extract_batch",
                               return_value=[{"ok": True, "markdown": markdown}]), \
                mock.patch.object(mineru_whole.ai_backfill, "mode",
                                  return_value="rule"), \
                mock.patch.object(mineru_whole, "document_of_with_images",
                                  side_effect=build), \
                mock.patch.object(recognize_shared, "save_back", side_effect=save):
            result = await mineru_whole._run_whole(
                "B-001", items, [0, 1, 2], _binding(), route, None,
                {"ok": True, "name": "原卷.pdf", "data": b"%PDF", "pages": 7})
        # 本地没有第 4 题：仍按云端题干建一条新题（item 无 id ⇒ 新 pending 行）。
        self.assertEqual(saved, ["p1", "p2", "new:4"])
        self.assertEqual(result["filled"], 3)
        self.assertEqual(result["attempted"], 3, "分母改用云端题数")
        self.assertEqual(result["missing_local"], [4])
        self.assertEqual(route["mineru_questions"], 3)
        self.assertEqual(route["missing_local"], [4])
        editor = (documents["4"].get("extensions") or {}).get("org.jiuzhang.editor") or {}
        self.assertNotIn("local_crop_missing", editor,
                         "自动切题已关闭，不再给旧黄条打标记")
        self.assertNotIn("local_crop_missing_question_no", editor)
        entries = {(entry["step"], entry["severity"]): entry["reason"]
                   for entry in route["failures"]}
        self.assertIn("没认出第 3 题", entries[(mineru_whole.WHOLE_STEP, "error")])
        self.assertFalse(any(entry.get("code") == "whole_missing_local_crop"
                             for entry in route["failures"]),
                         "缺本地图不再产生旧缺图 warning")
        missing = next(entry for entry in route["failures"]
                       if entry.get("code") == "whole_not_recognized")
        self.assertEqual(missing["question_no"], 3)
        self.assertIn("MinerU 原文缺这一题", missing["reason"])


class StemImageBackfillTest(unittest.IsolatedAsyncioTestCase):
    """整卷回填：本地整题裁图保留，云端题干图内联补回，页边水印不挂。"""

    VENN = "images/venn.jpg"
    WATERMARK = "images/watermark.jpg"
    PNG = b"\x89PNG\r\n\x1a\nstem-figure"
    MARKDOWN = (
        "2. 已知全集 $U=\\mathbf{R}$，集合 $A$、$B$，则图中阴影部分表示的集合为（）\n\n"
        "![](%s)\n\n![](%s)\n\n"
        "A. $(-2,0]$ B. $(2,5)$ C. $[-2,0]\\cup(2,5)$ D. $(-2,0]\\cup(2,5)$"
        % (VENN, WATERMARK))

    async def test_whole_run_attaches_stem_figure_and_keeps_local_crop(self) -> None:
        route = {"source_sha256": "abc"}
        item = _item(2)
        item["question"]["images"] = [
            {"id": "img_local", "role": "stem",
             "uri": "/static/pending/pimg_local.png"}]
        captured: dict = {}

        def save(_item, document, _batch_id, _origin, _failure=None, *, assets=None):
            captured["document"] = document
            captured["assets"] = list(assets or [])
            return True

        outcome = {
            "ok": True, "markdown": self.MARKDOWN,
            "images": {self.VENN: self.PNG, self.WATERMARK: self.PNG},
            "layout": [
                {"path": self.VENN, "page_idx": 0,
                 "bbox": [0.05, 0.32, 0.45, 0.66]},
                {"path": self.WATERMARK, "page_idx": 0,
                 "bbox": [0.86, 0.40, 0.96, 0.60]},
            ],
        }
        with mock.patch.object(mineru_extract, "extract_batch",
                               return_value=[outcome]), \
                mock.patch.object(mineru_whole.ai_backfill, "mode",
                                  return_value="rule"), \
                mock.patch.object(recognize_shared, "save_back", side_effect=save), \
                mock.patch.object(whole_anchor, "_stem_blacklisted",
                                  return_value=False), \
                mock.patch.object(mineru_whole, "region_anchors", return_value={}):
            result = await mineru_whole._run_whole(
                "B-900", [item], [0], _binding(), route, None,
                {"ok": True, "name": "原卷.pdf", "data": b"%PDF", "pages": 1})
        self.assertTrue(result["ok"], result)
        document = captured["document"]
        # 本地整题对照图在前，云端题干图在后；水印图不登记。
        self.assertEqual([row["id"] for row in document["images"]],
                         ["img_local", "img_fig_stem_2_0"])
        self.assertEqual(document["images"][0]["uri"],
                         "/static/pending/pimg_local.png")
        self.assertIn("![](asset://img_fig_stem_2_0)", document["stem"])
        self.assertNotIn("@@JZOIMG", document["stem"])
        self.assertEqual([asset["id"] for asset in captured["assets"]],
                         ["img_fig_stem_2_0"])


class WholeFailureTest(unittest.IsolatedAsyncioTestCase):
    """整卷失败只记一条整卷账，绝不改走单题批送（同一次识别不双打额度）。"""

    async def test_whole_failure_is_single_error_and_never_falls_back(self) -> None:
        route: dict = {}
        items = [_item(1), _item(2)]
        sent: list[list[str]] = []

        def fake_batch(files, _base, _token, **_kwargs):
            sent.append([name for name, _data in files])
            return [{"ok": False, "detail": "The read operation timed out"}]

        with mock.patch.object(mineru_whole, "decide",
                               return_value={"ok": True, "name": "原卷.pdf",
                                             "data": b"%PDF-7", "pages": 7}), \
                mock.patch.object(mineru_extract, "extract_batch", side_effect=fake_batch), \
                mock.patch.object(mineru.mineru_batching, "extract_in_batches") as per_item, \
                mock.patch.object(recognize_shared, "item_image_bytes") as images:
            result = await mineru.run("B-001", items, [0, 1], _binding(), route)
        self.assertTrue(result["whole"])
        self.assertFalse(result["ok"])
        self.assertEqual(sent, [["原卷.pdf"]])
        per_item.assert_not_called()
        images.assert_not_called()
        self.assertEqual([entry["step"] for entry in route["failures"]],
                         [mineru_whole.WHOLE_STEP])
        self.assertIn("The read operation timed out", route["failures"][0]["reason"])
        self.assertIn("整卷 MinerU 解析失败", route["note"])


class WholeRunTest(unittest.IsolatedAsyncioTestCase):
    """原文原样：一次提交原卷字节，回整卷 Markdown 按题号原位回填。"""

    MARKDOWN = ("1. 求 $x+1=2$ 的解。\n2. 计算 $2+2$。\n"
                "# 参考答案\n1. x=1\n2. 4\n")

    async def test_pdf_sent_once_and_backfilled(self) -> None:
        route: dict = {}
        notes: list[str] = []
        seen: list[list[tuple[str, bytes]]] = []
        saved: list[tuple[str, str]] = []

        def fake_batch(files, _base, _token, **_kwargs):
            seen.append(list(files))
            return [{"ok": True, "markdown": self.MARKDOWN, "detail": "ok"}]

        def save(item, document, _batch_id, origin, _failure=None, **_kwargs) -> bool:
            saved.append((item["id"], origin))
            self.assertFalse(document["stem"][:1].isdigit(), "题号不进题干")
            return True

        with mock.patch.object(mineru_whole, "decide",
                               return_value={"ok": True, "name": "原卷.pdf",
                                             "data": b"%PDF-7", "pages": 7}), \
                mock.patch.object(mineru_whole.ai_backfill, "mode",
                                  return_value="rule"), \
                mock.patch.object(mineru_extract, "extract_batch", side_effect=fake_batch), \
                mock.patch.object(recognize_shared, "save_back", side_effect=save), \
                mock.patch.object(recognize_shared, "item_image_bytes") as images:
            result = await mineru.run(
                "B-001", [_item(1), _item(2)], [0, 1], _binding(), route,
                on_progress=lambda snapshot: notes.append(str(snapshot.get("note") or "")))
        self.assertEqual(seen, [[("原卷.pdf", b"%PDF-7")]])
        images.assert_not_called()
        self.assertEqual(result["filled_indexes"], [0, 1])
        self.assertTrue(result["whole"])
        self.assertEqual(route["pdf_pages"], 7)
        self.assertEqual(route["markdown_questions"], [1, 2])
        self.assertEqual(saved, [("p1", "ingest.mineru"), ("p2", "ingest.mineru")])
        self.assertTrue(any("已将原卷整卷（7 页）" in note for note in notes))
        self.assertTrue(any("已回整卷 Markdown（认出 2 题）" in note for note in notes))
        self.assertTrue(any("整卷 Markdown 回填中：2/2 题" in note for note in notes))


class ChunkedSendTest(unittest.TestCase):
    """超限原卷：本地拆块 → 同批并行送 → 按页序拼成一份并修正图片/版面页码。"""

    CHUNKS = [
        {"name": "chunk_0001.pdf", "data": b"%PDF-one",
         "page_start": 1, "page_end": 200, "pages": 200},
        {"name": "chunk_0002.pdf", "data": b"%PDF-two",
         "page_start": 201, "page_end": 210, "pages": 10},
    ]
    DECISION = {"ok": True, "name": "大卷.pdf", "data": b"%PDF-full",
                "pages": 210, "chunked": True}

    def _outcomes(self) -> list[dict]:
        return [
            {"ok": True, "markdown": "1. 甲\n![](images/a.jpg)\n",
             "images": {"images/a.jpg": b"IMG-A1"},
             "layout": [{"path": "images/a.jpg", "page_idx": 0,
                         "bbox": [0.1, 0.1, 0.5, 0.5]}]},
            {"ok": True, "markdown": "2. 乙\n![](a.jpg)\n",
             "images": {"images/a.jpg": b"IMG-A2"},
             "layout": [{"path": "images/a.jpg", "page_idx": 3,
                         "bbox": [0.2, 0.2, 0.6, 0.6]}]},
        ]

    def test_chunks_are_sent_together_and_stitched(self) -> None:
        with mock.patch.object(mineru_whole.page_pdf, "split_pdf",
                               return_value=(self.CHUNKS, [])) as split, \
                mock.patch.object(mineru_whole.mineru_extract, "extract_batch",
                                  return_value=self._outcomes()) as send:
            result = mineru_whole.send(_binding(), self.DECISION, lambda event: None)
        split.assert_called_once()
        files = send.call_args.args[0]
        self.assertEqual([data for _name, data in files],
                         [b"%PDF-one", b"%PDF-two"])
        self.assertEqual([name for name, _data in files],
                         ["大卷_part01_p1-200.pdf", "大卷_part02_p201-210.pdf"])
        self.assertTrue(result["ok"])
        self.assertEqual(result["chunks"], 2)
        self.assertEqual(
            result["markdown"],
            "1. 甲\n![](images/c1_a.jpg)\n\n2. 乙\n![](images/c2_a.jpg)")
        self.assertEqual(result["images"], {"images/c1_a.jpg": b"IMG-A1",
                                            "images/c2_a.jpg": b"IMG-A2"})
        self.assertEqual([item["page_idx"] for item in result["layout"]], [0, 203])
        self.assertEqual([item["path"] for item in result["layout"]],
                         ["images/c1_a.jpg", "images/c2_a.jpg"])

    def test_one_failed_chunk_fails_the_whole_stitch_with_range(self) -> None:
        outcomes = self._outcomes()
        outcomes[1] = {"ok": False, "detail": "云端超时"}
        with mock.patch.object(mineru_whole.page_pdf, "split_pdf",
                               return_value=(self.CHUNKS, [])), \
                mock.patch.object(mineru_whole.mineru_extract, "extract_batch",
                                  return_value=outcomes):
            result = mineru_whole.send(_binding(), self.DECISION, lambda event: None)
        self.assertFalse(result["ok"])
        self.assertIn("第 2/2 块", result["detail"])
        self.assertIn("201–210 页", result["detail"])
        self.assertIn("云端超时", result["detail"])

    def test_split_failure_reports_reason_without_upload(self) -> None:
        with mock.patch.object(
                mineru_whole.page_pdf, "split_pdf",
                return_value=([], ["第 3 页单页超过单文件 200 MB 上限，拆不开"])), \
                mock.patch.object(mineru_whole.mineru_extract, "extract_batch") as send:
            result = mineru_whole.send(_binding(), self.DECISION, lambda event: None)
        self.assertFalse(result["ok"])
        self.assertIn("原卷拆分失败", result["detail"])
        self.assertIn("拆不开", result["detail"])
        send.assert_not_called()

    def test_non_chunked_decision_keeps_single_file_upload(self) -> None:
        decision = {"ok": True, "name": "原卷.pdf", "data": b"%PDF-small",
                    "pages": 7, "chunked": False}
        with mock.patch.object(mineru_whole.page_pdf, "split_pdf") as split, \
                mock.patch.object(mineru_whole.mineru_extract, "extract_batch",
                                  return_value=[{"ok": True, "markdown": "1. 甲"}]) as send:
            result = mineru_whole.send(_binding(), decision, lambda event: None)
        split.assert_not_called()
        self.assertEqual(send.call_args.args[0], [("原卷.pdf", b"%PDF-small")])
        self.assertEqual(result["markdown"], "1. 甲")


class FallbackTest(unittest.IsolatedAsyncioTestCase):
    """条件不满足：维持单题批送，回退原因写进 route note。"""

    async def test_over_limit_keeps_single_batch_and_notes_reason(self) -> None:
        route: dict = {}
        reason = "原卷共 201 页，超过整卷一次送的上限 200 页"

        with mock.patch.object(mineru_whole, "decide",
                               return_value={"ok": False, "reason": reason}), \
                mock.patch.object(recognize_shared, "item_image_bytes", return_value=b"png"), \
                mock.patch.object(mineru_extract, "extract_batch",
                                  return_value=[{"ok": True, "markdown": "1. 求 $x$",
                                                 "detail": ""}]), \
                mock.patch("app.core.ingest.service.build_documents",
                           return_value=([{"stem": "求 $x$"}], [])), \
                mock.patch.object(recognize_shared, "save_back", return_value=True):
            result = await mineru.run("B-001", [_item(1)], [0], _binding(), route)
        self.assertEqual(result["filled_indexes"], [0])
        self.assertFalse(result.get("whole"))
        self.assertIn("整卷一次送未走：" + reason, route["note"])


class RouterWholeTest(unittest.IsolatedAsyncioTestCase):
    """路由层不替整卷失败再补一条聚合账（整卷自己已记一条）。"""

    async def test_whole_failure_does_not_add_surface_entry(self) -> None:
        route: dict = {}
        whole = {"ok": False, "attempted": 2, "filled": 0, "filled_indexes": [],
                 "whole": True, "detail": "超时"}
        with mock.patch.object(recognize_router, "plan", return_value=("mineru",)), \
                mock.patch.object(recognize_router.ai_center, "find_mineru",
                                  return_value=_binding()), \
                mock.patch.object(recognize_router.recognize_mineru, "run",
                                  new=mock.AsyncMock(return_value=whole)):
            result = await recognize_router._fill_single(
                "mineru", "B-001", [_item(1), _item(2)], 2, route, None)
        self.assertEqual(route.get("failures") or [], [])
        self.assertTrue(result["done"])
        self.assertIn("整卷 MinerU 解析失败", route["note"])


class PdfTextFallbackTest(unittest.TestCase):
    """PDF 文本层兜底：带前缀版面文件名、父级 bbox 继承、缺题/缺选项/缺答案补回源文。"""

    def test_prefixed_layout_files_are_recognized(self) -> None:
        self.assertTrue(mineru_download._is_layout_file("out/abc_content_list.json"))
        self.assertTrue(mineru_download._is_layout_file("out/abc_middle.json"))
        self.assertTrue(mineru_download._is_layout_file("content_list.json"))
        self.assertFalse(mineru_download._is_layout_file("out/other.json"))

    def test_prefixed_layout_json_is_read_from_zip_with_page_and_bbox(self) -> None:
        import io
        import json as _json
        import zipfile

        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("out/full.md", "1. 题干\n![](images/a.jpg)\n")
            archive.writestr("out/images/a.jpg", b"\x89PNG\r\n\x1a\nimg")
            archive.writestr("out/abc_content_list.json", _json.dumps([
                {"page_idx": 3, "bbox": [100, 200, 400, 600],
                 "img_path": "images/a.jpg"},
            ]))
        markdown, images, layout = mineru_download.pick_package_full(buffer.getvalue())
        self.assertIn("题干", markdown)
        self.assertIn("out/images/a.jpg", images)
        self.assertEqual(layout, [{"path": "images/a.jpg", "page_idx": 3,
                                   "bbox": [0.1, 0.2, 0.4, 0.6]}])

    def test_layout_bbox_is_inherited_from_parent_block(self) -> None:
        data = {
            "pdf_info": [{
                "page_idx": 2,
                "para_blocks": [{
                    "bbox": [100, 200, 400, 600],
                    "lines": [{"spans": [{"image_path": "images/a.jpg"}]}],
                }],
            }],
        }
        records = mineru_download._collect_layout(data)
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["path"], "images/a.jpg")
        self.assertEqual(records[0]["page_idx"], 2)
        self.assertEqual(records[0]["bbox"], [0.1, 0.2, 0.4, 0.6])

    def test_b092_q10_is_inserted_from_pdf_text_block(self) -> None:
        markdown = (
            "## 二、多项选择题\n\n"
            "9. 光明学校调查，下列说法正确的是（ ）A.甲 B.乙 C.丙 D.丁\n\n"
            "11. 如图，正方形 ABCD 折叠，则（ ）A.甲 B.乙 C.丙 D.丁\n")
        parsed, tail = mineru_whole.split_with_tail_kinds(markdown)
        pdf_blocks = {
            10: {"text": "10．下列说法正确的是（ ）\n"
                         "A．用简单随机抽样个体 m 被抽到的概率是 0.2\n"
                         "B．一组数据的方差是 5\n"
                         "C．分位数是 17\n"
                         "D．标准差为 16",
                 "page_no": 2, "kind": "multiple_choice"},
            11: {"text": "11．如图，正方形 ABCD 折叠，则（ ）", "page_no": 2,
                 "kind": "multiple_choice"},
        }
        new_md, recovered = pdf_question_text.augment_markdown_from_pdf(
            markdown, parsed, [9, 10, 11], pdf_blocks)
        self.assertEqual([item["question_no"] for item in recovered], [10])
        self.assertEqual(recovered[0]["action"], "insert")
        parsed2, _tail = mineru_whole.split_with_tail_kinds(new_md)
        self.assertIn(10, [number for number, _text, _kind in parsed2])
        q10 = next(text for number, text, _kind in parsed2 if number == 10)
        self.assertIn("用简单随机抽样", q10)

    def test_b225_answer_section_is_read_from_pdf_text_layer(self) -> None:
        """B-225：MinerU 漏掉答案页前几题时，从 PDF 文本层答案区按题号补答案。"""
        fake_pages = [
            {"lines": [{"text": "1. 题干一 A.1 B.2 C.3 D.4", "top": 800, "left": 100}]},
            {"lines": [
                {"text": "第 2 页 共 2 页", "top": 900, "left": 100},
                {"text": "【1 题答案】", "top": 800, "left": 100},
                {"text": "【答案】B", "top": 780, "left": 100},
                {"text": "【2 题答案】", "top": 760, "left": 100},
                {"text": "【答案】C", "top": 740, "left": 100},
            ]},
        ]
        data = b"%PDF" + b"0" * 2048
        with mock.patch.object(pdf_question_text.page_pdf, "pdf_page_lines",
                               return_value=fake_pages):
            section = pdf_question_text.answer_section_from_pdf(data)
        self.assertEqual(section.splitlines(), [
            "【1 题答案】", "【答案】B", "【2 题答案】", "【答案】C"])
        markdown = "1. 题干一\n2. 题干二\n【1 题答案】\n【答案】B\n"
        parsed, tail = mineru_whole.split_with_tail_kinds(markdown)
        self.assertEqual([number for number, _text, _kind in parsed], [1, 2])
        self.assertTrue(tail.strip().startswith("【1 题答案】"))
        self.assertNotIn("题干二", tail)

    def test_b105_q2_options_are_appended_from_pdf_text(self) -> None:
        markdown = (
            "## 一、选择题\n\n"
            "2. 某个容量为 1000 的样本的频率分布直方图如下，则在区间上的数据的频数为（）\n\n"
            "3. 烟花三月的概率为（）A.1 B.2 C.3 D.4\n")
        parsed, _tail = mineru_whole.split_with_tail_kinds(markdown)
        pdf_blocks = {
            2: {"text": "2. 某个容量为 1000 的样本的频率分布直方图如下\n"
                        "A. 300 B. 30 C. 20 D. 200",
                "page_no": 1, "kind": "single_choice"},
            3: {"text": "3. 烟花三月的概率为（）A.1 B.2 C.3 D.4\n",
                "page_no": 1, "kind": "single_choice"},
        }
        new_md, recovered = pdf_question_text.augment_markdown_from_pdf(
            markdown, parsed, [2, 3], pdf_blocks)
        self.assertEqual([(item["question_no"], item["action"])
                          for item in recovered], [(2, "options")])
        parsed2, _tail = mineru_whole.split_with_tail_kinds(new_md)
        q2 = next(text for number, text, _kind in parsed2 if number == 2)
        self.assertIn("A. 300 B. 30 C. 20 D. 200", q2)
        self.assertNotIn("A. 300", next(text for number, text, _kind in parsed2
                                       if number == 3))


class WholeUpsertTest(unittest.IsolatedAsyncioTestCase):
    """AI 主结果按题号落池：缺行补建、真实落库数写 route、失败不悄悄回退。"""

    async def test_ai_accepted_question_without_row_is_inserted(self) -> None:
        route: dict = {}
        items = [_item(1), _item(2)]
        markdown = (
            "## 一、选择题\n\n"
            "1. 题干一 已知 $x=1$ （ ）A.1 B.2 C.3 D.4\n\n"
            "2. 题干二 已知 $x=2$ （ ）A.1 B.2 C.3 D.4\n\n"
            "3. 题干三 已知 $x=3$ （ ）A.1 B.2 C.3 D.4\n")
        saved: list[tuple[object, dict]] = []

        def save(item, document, _batch_id, _origin, _failure=None, **_kwargs):
            saved.append((item, document))
            return True

        async def fake_call(_binding, _system, _user, **_kwargs):
            import json as _json
            rows = []
            for number in (1, 2, 3):
                rows.append({
                    "content": ("题干%s 已知 $x=%d$ （ ） "
                                "A.1 B.2 C.3 D.4" % (["一", "二", "三"][number - 1], number)),
                    "answer_markdown": "[EXTRACTED_ORIGINAL]【答案】A",
                    "question_type": "single_choice",
                    "paper_question_no": str(number),
                    "difficulty": "L2", "source": "测试卷",
                    "referenced_images": [],
                })
            return {"content": _json.dumps({"questions": rows}, ensure_ascii=False),
                    "usage": {"prompt_tokens": 1000, "completion_tokens": 500},
                    "cache": {"hit_tokens": 0, "miss_tokens": 1000},
                    "finish_reason": "stop", "model": "mock"}

        from unittest import mock as _mock

        binding = SimpleNamespace(base_url="https://mineru.test", api_key="k",
                                  model="mineru")
        with _mock.patch.object(mineru_extract, "extract_batch",
                                return_value=[{"ok": True, "markdown": markdown}]), \
                _mock.patch.object(mineru_whole.ai_backfill, "mode", return_value="ai"), \
                _mock.patch.object(mineru_whole.whole_parse, "catalog_data",
                                   return_value={"modules": [], "difficulties": []}), \
                _mock.patch.object(mineru_whole.whole_parse, "_resolve_binding",
                                   return_value=SimpleNamespace(api_key="k", base_url="https://ai.test/v1",
                                                                model="mock", name="Mock",
                                                                reasoning_effort="", task="solve",
                                                                is_configured=True)), \
                _mock.patch.object(mineru_whole.whole_parse, "_call_model", side_effect=fake_call), \
                _mock.patch.object(recognize_shared, "save_back", side_effect=save), \
                _mock.patch.object(mineru_whole, "region_anchors", return_value={}), \
                _mock.patch.object(batches, "resequence_by_question_no", return_value=[]):
            result = await mineru_whole._run_whole(
                "B-UP", items, [0, 1], binding, route, None,
                {"ok": True, "name": "原卷.pdf", "data": b"%PDF", "pages": 1})
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["persisted"], 3)
        self.assertEqual(route["persisted_questions"], 3)
        self.assertEqual(route["mineru_questions"], 3)
        self.assertEqual(route["missing_question_nos"], [])
        numbers = [int((doc.get("source") or {}).get("question_no") or 0)
                   for _item_, doc in saved]
        self.assertEqual(sorted(numbers), [1, 2, 3])
        third = next(item for item, doc in saved
                     if str((doc.get("source") or {}).get("question_no")) == "3")
        self.assertNotIn("id", third, "库里没有第 3 题：按新行补建")
        self.assertEqual(third["page_no"], 1)

    async def test_pdf_answer_section_fills_ai_empty_answers(self) -> None:
        """B-225：AI 整卷答案为空时，用 PDF 文本层答案区兜底补齐，且记失败账前已回填。"""
        route: dict = {}
        items = [_item(1), _item(2)]
        markdown = (
            "## 一、选择题\n\n"
            "1. 题干一 已知 $x=1$ （ ）A.1 B.2 C.3 D.4\n\n"
            "2. 题干二 已知 $x=2$ （ ）A.1 B.2 C.3 D.4\n")
        saved: list[dict] = []

        def save(item, document, _batch_id, _origin, _failure=None, **_kwargs):
            saved.append(document)
            return True

        async def fake_call(_binding, _system, _user, **_kwargs):
            import json as _json
            rows = []
            for number in (1, 2):
                rows.append({
                    "content": ("题干%s 已知 $x=%d$ （ ） "
                                "A.1 B.2 C.3 D.4" % (
                                    ["一", "二"][number - 1], number)),
                    "answer_markdown": "",
                    "question_type": "single_choice",
                    "paper_question_no": str(number),
                    "difficulty": "L2", "source": "测试卷",
                    "referenced_images": [],
                })
            return {"content": _json.dumps({"questions": rows}, ensure_ascii=False),
                    "usage": {"prompt_tokens": 1000, "completion_tokens": 500},
                    "cache": {"hit_tokens": 0, "miss_tokens": 1000},
                    "finish_reason": "stop", "model": "mock"}

        binding = SimpleNamespace(base_url="https://mineru.test", api_key="k",
                                  model="mineru")
        pdf_answers = "【1 题答案】\n【答案】B\n【2 题答案】\n【答案】C\n"
        with mock.patch.object(mineru_extract, "extract_batch",
                               return_value=[{"ok": True, "markdown": markdown}]), \
                mock.patch.object(mineru_whole.ai_backfill, "mode", return_value="ai"), \
                mock.patch.object(pdf_question_text, "answer_section_from_pdf",
                                  return_value=pdf_answers), \
                mock.patch.object(mineru_whole.whole_parse, "catalog_data",
                                  return_value={"modules": [], "difficulties": []}), \
                mock.patch.object(mineru_whole.whole_parse, "_resolve_binding",
                                  return_value=SimpleNamespace(
                                      api_key="k", base_url="https://ai.test/v1",
                                      model="mock", name="Mock", reasoning_effort="",
                                      task="solve", is_configured=True)), \
                mock.patch.object(mineru_whole.whole_parse, "_call_model",
                                  side_effect=fake_call), \
                mock.patch.object(recognize_shared, "save_back", side_effect=save), \
                mock.patch.object(mineru_whole, "region_anchors", return_value={}), \
                mock.patch.object(batches, "resequence_by_question_no", return_value=[]):
            result = await mineru_whole._run_whole(
                "B-PDF", items, [0, 1], binding, route, None,
                {"ok": True, "name": "原卷.pdf", "data": b"%PDF", "pages": 1})
        self.assertTrue(result["ok"], result)
        self.assertEqual(route.get("pdf_text_answers"), [1, 2])
        by_no = {str((doc.get("source") or {}).get("question_no")): doc
                 for doc in saved}
        self.assertEqual((by_no["1"].get("answer") or {}).get("choice_keys"), ["B"])
        self.assertEqual((by_no["2"].get("answer") or {}).get("choice_keys"), ["C"])
        self.assertFalse([
            item for item in (route.get("failures") or [])
            if item.get("code") == "whole_answer_missing"])


class WholePageVerifyTest(unittest.IsolatedAsyncioTestCase):
    """MinerU 整卷回填落池前对照原页整页图做视觉复核：回执先于落池写入。"""

    MARKDOWN = "1. 求 $x+1=2$ 的解。\n"

    def _doc(self, block: str, number: int, _section: str = "", **_kwargs):
        return ({
            "type": "solution", "stem": block,
            "extensions": {"org.jiuzhang.editor": {"source_evidence": {
                "source_page": 1, "source_start": 0, "source_end": 16}}},
        }, {}, {})

    async def _run(self, replies, *, configured: bool = True):
        from app.core.ingest.recognize import page_verify

        route: dict = {}
        saved: list[dict] = []

        def save(_item, document, _batch_id, _origin, _failure=None, **_kwargs):
            saved.append(document)
            return True

        class FakeProvider:
            def __init__(self):
                self.calls = []

            async def chat_completion(self, **kwargs):
                self.calls.append(kwargs)
                reply = replies.pop(0) if replies else {"verdict": "uncertain"}
                return {"content": __import__("json").dumps(reply, ensure_ascii=False)}

        fake = FakeProvider()
        binding = SimpleNamespace(is_configured=configured, api_key="k",
                                  base_url="http://x", model="m", name="测试")
        with mock.patch.object(mineru_extract, "extract_batch",
                               return_value=[{"ok": True, "markdown": self.MARKDOWN}]), \
                mock.patch.object(mineru_whole.ai_backfill, "mode", return_value="rule"), \
                mock.patch.object(mineru_whole, "document_of_with_images",
                                  side_effect=self._doc), \
                mock.patch.object(mineru_whole, "region_anchors", return_value={}), \
                mock.patch.object(mineru_whole, "_page_entries_for_verify",
                                  return_value=[{"page": 1, "name": "p1.png",
                                                 "uri": "/static/pending/p1.png"}]), \
                mock.patch.object(mineru_whole, "_ocr_binding", return_value=binding), \
                mock.patch.object(page_verify, "_page_data_url",
                                  return_value="data:image/png;base64,AA=="), \
                mock.patch.object(page_verify, "OpenAICompatibleProvider",
                                  return_value=fake), \
                mock.patch.object(recognize_shared, "save_back", side_effect=save):
            result = await mineru_whole._run_whole(
                "B-PV", [_item(1)], [0], _binding(), route, None,
                {"ok": True, "name": "原卷.pdf", "data": b"%PDF", "pages": 1})
        return result, route, saved, fake

    async def test_verify_pass_writes_vision_receipt(self) -> None:
        result, route, saved, fake = await self._run(
            [{"verdict": "pass", "reason": "与原页一致"}])
        self.assertTrue(result["ok"])
        self.assertEqual(route["vision_verify"]["pass"], 1)
        self.assertEqual(len(fake.calls), 1)
        evidence = saved[0]["extensions"]["org.jiuzhang.editor"]["source_evidence"]
        self.assertEqual(evidence["verified_by"], "vision")
        self.assertEqual(evidence["source_page"], 1)
        self.assertFalse(evidence["stale"])
        self.assertEqual(evidence["vision_review"]["verdict"], "pass")

    async def test_verify_mismatch_corrected_needs_second_confirm(self) -> None:
        result, route, saved, fake = await self._run([
            {"verdict": "mismatch", "reason": "题干漏字",
             "issues": [{"field": "stem", "corrected": "1. 求 $x+1=3$ 的解。"}]},
            {"verdict": "pass", "reason": "修正与原页一致"},
        ])
        self.assertTrue(result["ok"])
        self.assertEqual(route["vision_verify"]["corrected"], 1)
        self.assertEqual(len(fake.calls), 2)
        self.assertEqual(saved[0]["stem"], "1. 求 $x+1=3$ 的解。")
        evidence = saved[0]["extensions"]["org.jiuzhang.editor"]["source_evidence"]
        self.assertEqual(evidence["verified_by"], "vision")

    async def test_unconfigured_ocr_skips_verify_without_blocking_save(self) -> None:
        result, route, saved, fake = await self._run([], configured=False)
        self.assertTrue(result["ok"])
        self.assertEqual(len(saved), 1)
        self.assertEqual(len(fake.calls), 0)
        self.assertNotIn("vision_verify", route)


if __name__ == "__main__":
    unittest.main()
