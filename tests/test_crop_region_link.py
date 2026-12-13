# -*- coding: utf-8 -*-
"""自动切题框 ↔ 待审题的绑定：页框上的 ``pending_id`` 必须真的写回页图。

回归 2026-12-09 的「微调框后题图不重切」：自动切图跑在子进程里，裁图返回的
``crop["region"]`` 是反序列化副本；早期代码把 pending_id 写在副本上，再拿原始
``page_images`` 落库，结果页框永远显示「仅坐标」，拖框保存只改坐标、不重切题图。
另给老批次补一条按题号回链的读时兜底。
"""

from __future__ import annotations

try:  # 录题后端已迁入插件：把模块名挂回历史路径供断言复用
    from tests import editor_v2_support  # noqa: F401
except ModuleNotFoundError:  # 直接按脚本路径运行时补一次仓库根
    import sys as _sys, pathlib as _path
    _sys.path.insert(0, str(_path.Path(__file__).resolve().parents[1]))
    from tests import editor_v2_support  # noqa: F401

import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.ingest import route as ingest_route  # noqa: E402
from app.core.pending import service as pending_service  # noqa: E402
from app.core.pending.batch import batches as pending_batches  # noqa: E402


def _region(no: int, x: float, y: float) -> dict:
    return {"no": no, "x": x, "y": y, "w": 400.0, "h": 120.0,
            "label": f"{no}. 第{no}题", "text": f"{no}. 第{no}题"}


class AutoSplitRegionLinkTest(unittest.TestCase):
    def test_pending_ids_are_written_back_to_page_images(self) -> None:
        """裁图区段是子进程里反序列化出的副本：绑定必须落回 page_images 原件。"""
        pages = [{
            "name": "pimg_page0001.png", "uri": "/static/pending/pimg_page0001.png",
            "page": 1, "width": 1000.0, "height": 1400.0,
            "regions": [_region(1, 10.0, 10.0), _region(2, 10.0, 200.0)],
        }]
        # 与真实裁图一致：crop["region"] 是**另一份**对象，不是 pages 里的原件。
        crops = {1: [
            {"index": 0, "no": 1, "region": _region(1, 10.0, 10.0),
             "png": b"\x89PNG-1", "width": 400, "height": 120},
            {"index": 1, "no": 2, "region": _region(2, 10.0, 200.0),
             "png": b"\x89PNG-2", "width": 400, "height": 120},
        ]}
        with mock.patch.object(ingest_route.page_render, "crop_pdf_regions",
                               return_value=(crops, [])), \
                mock.patch.object(ingest_route.tailcut, "split_unlabelled_tail",
                                  return_value=[]), \
                mock.patch.object(ingest_route.guards, "apply_chain_guards",
                                  return_value=[]), \
                mock.patch.object(ingest_route.crosspage, "stitch_cross_questions",
                                  return_value=({}, {}, [])), \
                mock.patch.object(pending_service, "save_draft",
                                  return_value={"saved_ids": ["p_aaa", "p_bbb"]}), \
                mock.patch.object(pending_service, "set_batch_pages") as set_pages:
            notes = ingest_route.auto_split_pages(
                "样卷.pdf", b"%PDF-1.7", "B-001", pages, layout={})

        self.assertEqual(notes, [])
        self.assertEqual([region.get("pending_id") for region in pages[0]["regions"]],
                         ["p_aaa", "p_bbb"])
        set_pages.assert_called_once()
        # 落库的那份页图就是带绑定的原件（不是裁图副本）。
        self.assertIs(set_pages.call_args.args[1], pages)


class RegionLinkBackfillTest(unittest.TestCase):
    def _item(self, pending_id: str, number: str, page_no: int) -> dict:
        return {"id": pending_id, "page_no": page_no,
                "question": {"source": {"question_no": number}}}

    def test_legacy_regions_link_by_question_no(self) -> None:
        pages = [{"page": 1, "regions": [
            {"no": 1, "label": "6. 已知函数", "text": "6. 已知函数"},
            {"no": 2, "label": "7. 已知函数", "text": "7. 已知函数"},
            {"no": 3, "label": "没有题号的框", "text": "没有题号的框"},
        ]}]
        items = [self._item("p_6", "6", 1), self._item("p_7", "7", 1)]
        pending_batches._backfill_region_links(pages, items)
        self.assertEqual([region.get("pending_id") for region in pages[0]["regions"]],
                         ["p_6", "p_7", None])

    def test_duplicate_number_is_narrowed_by_page(self) -> None:
        pages = [{"page": 1, "regions": [{"no": 1, "label": "6. 甲"}]},
                 {"page": 2, "regions": [{"no": 1, "label": "6. 乙"}]}]
        items = [self._item("p_6a", "6", 1), self._item("p_6b", "6", 2)]
        pending_batches._backfill_region_links(pages, items)
        self.assertEqual(pages[0]["regions"][0]["pending_id"], "p_6a")
        self.assertEqual(pages[1]["regions"][0]["pending_id"], "p_6b")

    def test_cross_page_pieces_share_one_item(self) -> None:
        pages = [{"page": 1, "regions": [{"no": 1, "label": "12. 跨页题"}]},
                 {"page": 2, "regions": [{"no": 1, "label": "12. 跨页题（续）"}]}]
        items = [self._item("p_12", "12", 1)]
        pending_batches._backfill_region_links(pages, items)
        self.assertEqual(pages[0]["regions"][0]["pending_id"], "p_12")
        self.assertEqual(pages[1]["regions"][0]["pending_id"], "p_12")

    def test_ambiguous_number_without_page_hit_is_not_guessed(self) -> None:
        pages = [{"page": 3, "regions": [{"no": 1, "label": "6. 甲"}]}]
        items = [self._item("p_6a", "6", 1), self._item("p_6b", "6", 2)]
        pending_batches._backfill_region_links(pages, items)
        self.assertNotIn("pending_id", pages[0]["regions"][0])


if __name__ == "__main__":
    unittest.main()
