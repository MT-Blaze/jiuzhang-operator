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

from app.core.ingest.recognize import (mineru, mineru_extract, mineru_whole,
                                       router as recognize_router, whole_anchor)
from app.core.ingest.recognize import shared as recognize_shared
from app.core.pending import assets, db as pending_db
from app.core.pending.batch import batches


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
    """X 驱动：云端认出的每个题号都建题；本地缺图只标记，不再整题丢弃。"""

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
        editor = documents["4"]["extensions"]["org.jiuzhang.editor"]
        self.assertTrue(editor["local_crop_missing"])
        self.assertEqual(editor["local_crop_missing_question_no"], 4)
        entries = {(entry["step"], entry["severity"]): entry["reason"]
                   for entry in route["failures"]}
        self.assertIn("整卷第 4 题云端认出、本地未切出图",
                      entries[(mineru_whole.MISSING_IMAGE_STEP, "warn")])
        self.assertIn("没认出第 3 题", entries[(mineru_whole.WHOLE_STEP, "error")])
        created = next(entry for entry in route["failures"]
                       if entry.get("code") == "whole_missing_local_crop")
        self.assertEqual(created["question_no"], 4)
        self.assertEqual(created["severity"], "warn")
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


if __name__ == "__main__":
    unittest.main()
