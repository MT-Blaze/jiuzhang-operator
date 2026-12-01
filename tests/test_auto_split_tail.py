"""自动切题补两个真实缺口（#TAIL-CUT）：独立题号行 + 块内无号尾题第二刀。

全部用合成页图与行清单，跑真插件代码：``regions._PDF_HEAD``、``render.tailcut``、
``recognize.guards``。运行：``.venv/Scripts/python.exe -m unittest tests.test_auto_split_tail``
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
try:
    from app.core.config import plugin_source_root

    _source = plugin_source_root()
except Exception:  # noqa: BLE001 - 按脚本路径直跑时回落同级插件仓
    _source = None
_PLUGIN_ROOT = Path(_source) if _source else _ROOT.parent / "jiuzhang-plugins" / "src"
sys.path.insert(0, str(_PLUGIN_ROOT / "org.jiuzhang.editor"))

from backend.ingest.render import regions, tailcut  # noqa: E402
from backend.ingest.recognize import guards  # noqa: E402

_WIDTH = 1000.0
_HEIGHT = 1000.0


def _line(text: str, left: float, top: float, bottom: float | None = None) -> dict:
    return {"text": text, "left": left, "top": top,
            "bottom": top + 50.0 if bottom is None else bottom}


def _region(no: int, y: float = 100.0, h: float = 900.0) -> dict:
    return {"no": no, "x": 0.0, "y": y, "w": _WIDTH, "h": h,
            "label": "%d." % no, "text": ""}


def _block_lines(candidates: list[dict] | None = None) -> list[dict]:
    """Q6 块：题干 + A–D（D 的 top 低于 C 但纵向重叠，制造行序倒挂）。"""
    lines = [
        _line("6. 如图所示的正六棱柱，求它的表面积", 100, 110, 160),
        _line("A. 3√3+24", 100, 200, 240),
        _line("B. 12√3+16", 500, 200, 240),
        _line("C. 12√3+24", 100, 260, 300),
        _line("D. 3√3+24", 500, 255, 305),
    ]
    lines.extend(candidates if candidates is not None
                 else [_line("在锐角三角形ABC中，求周长的取值范围", 110, 400, 450)])
    return lines


def _pages(lines: list[dict], regions_list: list[dict]) -> list[dict]:
    return [{"page": 1, "width": _WIDTH, "height": _HEIGHT, "regions": regions_list}]


def _split(lines: list[dict], next_head: str = "8.",
           regions_list: list[dict] | None = None) -> tuple[list[str], list[dict]]:
    pages = _pages(lines, regions_list or [_region(6)])
    by_page = {1: lines, 2: [_line(next_head + " 下一题题干", 100, 100, 150)]}
    notes = tailcut.split_unlabelled_tail(pages, by_page)
    return notes, pages


class HeadRegexTest(unittest.TestCase):
    """独立成行的「18.」也要认；原有口径不松不紧。"""

    def test_bare_number_head_is_recognised(self) -> None:
        matched = regions._PDF_HEAD.match("18.")
        self.assertIsNotNone(matched)
        self.assertEqual(matched.group(1), "18")

    def test_head_with_text_still_recognised(self) -> None:
        self.assertIsNotNone(regions._PDF_HEAD.match("18. 如图"))

    def test_number_without_dot_is_not_head(self) -> None:
        self.assertIsNone(regions._PDF_HEAD.match("18"))

    def test_decimal_line_keeps_old_behaviour(self) -> None:
        self.assertIsNotNone(regions._PDF_HEAD.match("1.5"))

    def test_instruction_line_still_filtered(self) -> None:
        self.assertTrue(regions._PDF_INSTRUCTION.search("注意事项 3. xx"))


class SplitTest(unittest.TestCase):
    """A–D 组之后恰好一条正文候选才切；切出 N 与 N+1 且首尾相接。"""

    def test_tail_is_split_into_two_regions(self) -> None:
        lines = _block_lines()
        notes, pages = _split(lines)
        self.assertEqual(len(notes), 1)
        self.assertIn("第 7 题", notes[0])
        blocks = pages[0]["regions"]
        self.assertEqual([block["no"] for block in blocks], [6, 7])
        head, tail = blocks
        self.assertFalse(head.get("inferred"))
        self.assertTrue(tail.get("inferred"))
        self.assertEqual(tail["label"], "第 7 题（原卷无题号，自动补切）")
        self.assertIn("6. 如图所示的正六棱柱", head["text"])
        self.assertIn("D. 3√3+24", head["text"])
        self.assertNotIn("在锐角三角形", head["text"])
        self.assertTrue(tail["text"].startswith("在锐角三角形ABC中"))
        self.assertNotIn("D. 3√3+24", tail["text"])
        self.assertAlmostEqual(head["y"] + head["h"], tail["y"])
        self.assertAlmostEqual(tail["y"] + tail["h"], 1000.0)
        self.assertAlmostEqual(tail["y"], 392.0)

    def test_inverted_option_tops_still_read_as_abcd(self) -> None:
        bands = tailcut._bands(_block_lines())
        self.assertIsNotNone(tailcut._option_band(bands))

    def test_ledger_gets_warn_entry(self) -> None:
        ledger = {"failures": [], "progress": [], "seq": 0}
        pages = _pages(_block_lines(), [_region(6)])
        tailcut.split_unlabelled_tail(
            pages, {1: _block_lines(), 2: [_line("8. 下一题", 100, 100, 150)]},
            ledger=ledger, file="卷.pdf")
        entry = ledger["failures"][0]
        self.assertEqual(entry["step"], "自动切题·无号题")
        self.assertEqual(entry["severity"], "warn")
        self.assertIn("第 7 题原卷没有题号", entry["reason"])


class NoCutTest(unittest.TestCase):
    """触发条件缺一条都不切，只留原块。"""

    def _assert_untouched(self, lines: list[dict], next_head: str = "8.") -> None:
        notes, pages = _split(lines, next_head)
        self.assertEqual(notes, [])
        blocks = pages[0]["regions"]
        self.assertEqual(len(blocks), 1)
        self.assertEqual((blocks[0]["y"], blocks[0]["h"]), (100.0, 900.0))

    def test_no_candidate_stays_put(self) -> None:
        self._assert_untouched(_block_lines([]))

    def test_two_candidates_stay_put(self) -> None:
        lines = _block_lines([
            _line("在锐角三角形ABC中，求周长的取值范围", 110, 400, 450),
            _line("在直角三角形DEF中，求面积的最大值", 120, 500, 550),
        ])
        self._assert_untouched(lines)

    def test_centred_candidate_stays_put(self) -> None:
        self._assert_untouched(_block_lines([
            _line("居中排的亲爱家长朋友速来了解详情", 800, 400, 450)]))

    def test_subquestion_marker_candidate_stays_put(self) -> None:
        self._assert_untouched(_block_lines([
            _line("（1）求三角形周长的取值范围", 110, 400, 450)]))

    def test_next_number_is_n_plus_one_stays_put(self) -> None:
        self._assert_untouched(_block_lines(), next_head="7.")


class MissingReportTest(unittest.TestCase):
    """切完题号 1..8 无缺口，漏题提醒消失。"""

    def _pages_with_gap(self, extra: int) -> list[dict]:
        return [
            {"page": 1, "width": _WIDTH, "height": _HEIGHT,
             "regions": [_region(n) for n in range(1, 7)]},
            {"page": 2, "width": _WIDTH, "height": _HEIGHT,
             "regions": [_region(extra)]},
        ]

    def test_missing_warn_disappears_after_split(self) -> None:
        before = self._pages_with_gap(8)
        ledger = {"failures": [], "progress": [], "seq": 0}
        guards.apply_chain_guards(before, {1: []}, ledger=ledger, file="卷.pdf")
        self.assertIn("自动切题·漏题",
                      [entry["step"] for entry in ledger["failures"]])

        lines = _block_lines()
        split_pages = self._pages_with_gap(8)
        notes = tailcut.split_unlabelled_tail(
            split_pages, {1: lines, 2: [_line("8. 下一题", 100, 100, 150)]})
        self.assertEqual(len(notes), 1)
        after = {"failures": [], "progress": [], "seq": 0}
        guards.apply_chain_guards(split_pages, {1: []}, ledger=after, file="卷.pdf")
        self.assertNotIn("自动切题·漏题",
                         [entry["step"] for entry in after["failures"]])


if __name__ == "__main__":
    unittest.main()
