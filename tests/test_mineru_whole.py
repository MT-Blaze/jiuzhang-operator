"""整卷送 MinerU（2.27.9 卡）：原卷 PDF 一次送、Markdown 按题号回填、回退单题批送。

全用假传输层与假批次库：``extract_batch`` 只回构造好的 Markdown，绝不真调云端；
``decide`` 的页数用假 pypdfium2，批库只给 ``source_backup``，不碰真实 ``data/``。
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
                                       router as recognize_router)
from app.core.ingest.recognize import shared as recognize_shared
from app.core.pending import assets, db as pending_db
from app.core.pending.batch import batches


def _binding() -> SimpleNamespace:
    return SimpleNamespace(base_url="https://mineru.test", api_key="k", model="mineru")


def _item(question_no: int, page_no: int = 1) -> dict:
    return {"id": "p%d" % question_no, "page_no": page_no,
            "question": {"stem": "本地题干", "source": {"question_no": str(question_no)}}}


def _doc(number: int) -> mock.MagicMock:
    document = mock.MagicMock()
    document.__len__.return_value = number
    return document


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


class DecideTest(unittest.TestCase):
    """整卷条件：PDF、页数 ≤40、副本读得出；其余回退单题批送。"""

    def _decide(self, path: Path, pages: int, backup: str = "原卷.pdf") -> dict:
        with mock.patch.object(pending_db, "connect", return_value=mock.MagicMock()), \
                mock.patch.object(batches, "batch_row",
                                  return_value={"source_backup": backup}), \
                mock.patch.object(assets, "backup_paths", return_value=[path]), \
                mock.patch("pypdfium2.PdfDocument", return_value=_doc(pages)):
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

    def test_over_40_pages_falls_back_with_reason(self) -> None:
        with TemporaryDirectory() as folder:
            path = Path(folder) / "原卷.pdf"
            path.write_bytes(b"%PDF")
            decision = self._decide(path, 41)
        self.assertFalse(decision["ok"])
        self.assertIn("41 页", decision["reason"])
        self.assertIn("40 页", decision["reason"])

    def test_non_pdf_or_missing_copy_falls_back(self) -> None:
        with TemporaryDirectory() as folder:
            path = Path(folder) / "原卷.docx"
            path.write_bytes(b"PK")
            decision = self._decide(path, 7, backup="原卷.docx")
        self.assertFalse(decision["ok"])
        self.assertIn("没有原卷 PDF 副本", decision["reason"])


class MappingTest(unittest.IsolatedAsyncioTestCase):
    """Markdown 题号 ↔ 本地 source.question_no：对上的回填，两边差的各自记账。"""

    async def test_markdown_numbers_map_and_flag_missing(self) -> None:
        route: dict = {}
        items = [_item(1), _item(2), _item(3)]
        saved: list[str] = []
        markdown = "1. 甲\n2. 乙\n4. 丁\n"

        def save(item, _document, _batch_id, _origin, _failure=None) -> bool:
            saved.append(item["id"])
            return True

        with mock.patch.object(mineru_extract, "extract_batch",
                               return_value=[{"ok": True, "markdown": markdown}]), \
                mock.patch.object(mineru_whole, "document_of",
                                  side_effect=lambda block, _number: {"stem": block}), \
                mock.patch.object(recognize_shared, "save_back", side_effect=save):
            result = await mineru_whole._run_whole(
                "B-001", items, [0, 1, 2], _binding(), route, None,
                {"ok": True, "name": "原卷.pdf", "data": b"%PDF", "pages": 7})
        self.assertEqual(saved, ["p1", "p2"])
        self.assertEqual(result["filled"], 2)
        self.assertTrue(result["whole"])
        entries = {(entry["step"], entry["severity"]): entry["reason"]
                   for entry in route["failures"]}
        self.assertIn("整卷认出第 4 题，本地漏切",
                      entries[(mineru_whole.MISSING_STEP, "warn")])
        self.assertIn("没认出第 3 题", entries[(mineru_whole.WHOLE_STEP, "error")])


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

        def save(item, document, _batch_id, origin, _failure=None) -> bool:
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


class FallbackTest(unittest.IsolatedAsyncioTestCase):
    """条件不满足：维持单题批送，回退原因写进 route note。"""

    async def test_over_limit_keeps_single_batch_and_notes_reason(self) -> None:
        route: dict = {}
        reason = "原卷共 41 页，超过整卷一次送的上限 40 页"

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
