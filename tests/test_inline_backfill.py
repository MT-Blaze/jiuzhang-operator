# -*- coding: utf-8 -*-
"""行内位图公式原位回填（#INLINE-BACKFILL）：缝位判定＋置信闸＋接线回退。

覆盖：缝位插入（CJK 缝/空缝/数学串邻接）／多 span 同行 x 序／压字闸／
缝唯一闸／间隙相容闸／归一跨缝回退／题干行唯一命中／无锚点回退待核／
识别失败与空 latex 回退／开关回退旧行为／_pdf_text_lines 同源字符框／
anchor_spans 坐标往返／ledger_stats 回填摘要／选项行回填（#BACKFILL-OPTIONS：
跨 stem＋options 唯一命中、串选项拒、标号变体、开关回退）。
运行：``.venv/Scripts/python.exe -m unittest tests.test_inline_backfill``
"""

from __future__ import annotations

import asyncio
import unittest
from unittest import mock

from app.core.content import scan_text
from app.core.ingest import route
from app.core.ingest.recognize import formula, inline_backfill as ib
from app.core.ingest.render import regions

PAGE_W, PAGE_H = 600.0, 800.0
PIXEL_W, PIXEL_H = 1200.0, 1600.0
REGION = {"x": 100.0, "y": 50.0, "w": 800.0, "h": 300.0}
NEWLINE = ("\n", (0.0, 0.0, 0.0, 0.0))


def _line(text: str, left0: float = 150.0, step: float = 10.0,
          bottom: float = 700.0, top: float = 712.0) -> dict:
    """合成一行：非空白字符各占 step 宽；空格无字符框（与真实行清单同口径）。"""
    boxes = [(i, i + 1, left0 + i * step, left0 + i * step + step - 1)
             for i in range(len(text)) if text[i] != " "]
    return {"text": text, "left": left0, "bottom": bottom, "right": left0 + len(text) * step,
            "top": top, "missing": 0, "char_boxes": boxes}


def _img(line: dict, start: int, end: int, shrink: float = 0.5) -> tuple:
    """缝 (start, end) 对应的图框：左右各留 shrink 点间隙。"""
    left = line["left"] + (start - 1) * 10 + 9 + shrink
    right = line["left"] + end * 10 - shrink
    return (left, 701.0, right, 711.0)


class FindGapTest(unittest.TestCase):
    def test_cjk_gap_with_space(self) -> None:
        line = _line("夹角为 ，则")
        self.assertEqual(ib.find_gap(line, _img(line, 3, 4)), (3, 4))

    def test_empty_gap(self) -> None:
        line = _line("夹角为，则")
        self.assertEqual(ib.find_gap(line, _img(line, 3, 3, shrink=0.2)), (3, 3))

    def test_math_neighbor_gap(self) -> None:
        line = _line("已知 x= ，则", step=8.0)
        img = (line["left"] + 4 * 8 + 7 + 0.5, 701.0, line["left"] + 6 * 8 - 0.5, 711.0)
        self.assertEqual(ib.find_gap(line, img), (5, 6))

    def test_image_over_char_rejected(self) -> None:
        line = _line("夹角为 ，则")
        img = (175.0, 701.0, 185.0, 711.0)  # 压住「为」(170-179)
        self.assertIsNone(ib.find_gap(line, img))

    def test_center_outside_band_rejected(self) -> None:
        line = _line("夹角为 ，则")
        img = (179.5, 750.0, 189.5, 760.0)
        self.assertIsNone(ib.find_gap(line, img))

    def test_no_left_neighbor_rejected(self) -> None:
        line = _line(" ，则")
        self.assertIsNone(ib.find_gap(line, (40.0, 701.0, 49.0, 711.0)))

    def test_no_right_neighbor_rejected(self) -> None:
        line = _line("夹角为 ")
        self.assertIsNone(ib.find_gap(line, (179.5, 701.0, 189.5, 711.0)))

    def test_far_gap_rejected(self) -> None:
        line = _line("夹角为 ，则")
        img = (179.5, 701.0, 180.5, 711.0)
        wide = dict(line, char_boxes=[(0, 1, 50.0, 59.0), (2, 3, 170.0, 179.0),
                                      (4, 5, 300.0, 309.0)])
        self.assertIsNone(ib.find_gap(wide, img))

    def test_tied_left_edge_rejected(self) -> None:
        line = _line("夹角为 ，则")
        boxes = list(line["char_boxes"]) + [(1, 2, 160.0, 179.0)]
        self.assertIsNone(ib.find_gap(dict(line, char_boxes=boxes), _img(line, 3, 4)))

    def test_empty_text_rejected(self) -> None:
        self.assertIsNone(ib.find_gap(_line(""), (179.5, 701.0, 189.5, 711.0)))


class FillLineTest(unittest.TestCase):
    def test_insert_into_space_gap(self) -> None:
        text = "夹角为 ，则"
        self.assertEqual(ib.fill_line(text, [(3, 4, r"30^\circ")]),
                         "夹角为 $30^\\circ$ ，则")

    def test_insert_into_empty_gap(self) -> None:
        self.assertEqual(ib.fill_line("夹角为，则", [(3, 3, "x")]), "夹角为$x$，则")

    def test_multi_inserts_x_order(self) -> None:
        text = "若 a= 且 b= ，求"
        out = ib.fill_line(text, [(9, 10, "2"), (4, 5, "1")])
        self.assertEqual(out, "若 $a=$ $1$ 且 $b=$ $2$ ，求")

    def test_overlapping_inserts_rejected(self) -> None:
        self.assertIsNone(ib.fill_line("夹角为 ，则", [(3, 4, "a"), (3, 4, "b")]))

    def test_cross_run_normalization_rejected(self) -> None:
        text = "x < y 恒成立"
        self.assertIsNone(ib.fill_line(text, [(3, 4, "1")]))

    def test_dollar_in_latex_rejected(self) -> None:
        self.assertIsNone(ib.fill_line("夹角为 ，则", [(3, 4, "$x$")]))

    def test_math_run_prefix_consistent(self) -> None:
        text = "已知 x= ，则"
        self.assertEqual(ib.fill_line(text, [(5, 6, "2")]), "已知 $x=$ $2$ ，则")


class BackfillStemTest(unittest.TestCase):
    def test_single_line_hit(self) -> None:
        stem = "夹角为 ，则\n第二行"
        new, n = ib.backfill_stem(stem, [{"line_text": "夹角为 ，则",
                                          "inserts": [(3, 4, "x")]}])
        self.assertEqual(n, 1)
        self.assertEqual(new, "夹角为 $x$ ，则\n第二行")

    def test_number_stripped_first_line(self) -> None:
        raw = "1. 夹角为 ，则"
        stem = scan_text.parse_scan_text(raw)["stem"]
        new, n = ib.backfill_stem(stem, [{"line_text": raw, "inserts": [(6, 7, "x")]}])
        self.assertEqual(n, 1)
        self.assertEqual(new, "夹角为 $x$ ，则")

    def test_ambiguous_line_rejected(self) -> None:
        stem = "夹角为 ，则\n夹角为 ，则"
        new, n = ib.backfill_stem(stem, [{"line_text": "夹角为 ，则",
                                          "inserts": [(3, 4, "x")]}])
        self.assertEqual(n, 0)
        self.assertEqual(new, stem)

    def test_line_absent_rejected(self) -> None:
        stem = "别的题干"
        new, n = ib.backfill_stem(stem, [{"line_text": "夹角为 ，则",
                                          "inserts": [(3, 4, "x")]}])
        self.assertEqual(n, 0)
        self.assertEqual(new, stem)

    def test_multi_spans_same_line_counted(self) -> None:
        text = "若 a= 且 b= ，求"
        new, n = ib.backfill_stem(scan_text._line_to_latex(text),
                                  [{"line_text": text,
                                    "inserts": [(4, 5, "1"), (9, 10, "2")]}])
        self.assertEqual(n, 2)
        self.assertEqual(new, "若 $a=$ $1$ 且 $b=$ $2$ ，求")


class BackfillQuestionTest(unittest.TestCase):
    """选项行回填（#BACKFILL-OPTIONS）：命中计数跨 stem＋全部 options。"""

    def test_option_line_hit(self) -> None:
        options = [{"key": "A", "content": "夹角为 ，则"},
                   {"key": "B", "content": "直角"}]
        stem, opts, n = ib.backfill_question(
            "求夹角大小", options,
            [{"line_text": "A. 夹角为 ，则", "inserts": [(6, 7, "x")]}])
        self.assertEqual(n, 1)
        self.assertEqual(stem, "求夹角大小")
        self.assertEqual(opts[0]["content"], "夹角为 $x$ ，则")
        self.assertEqual(opts[1]["content"], "直角")
        self.assertEqual(options[0]["content"], "夹角为 ，则")

    def test_option_hit_matches_parse_scan_text(self) -> None:
        parsed = scan_text.parse_scan_text("1. 求夹角\nA. 夹角为 ，则\nB. 直角")
        stem, opts, n = ib.backfill_question(
            parsed["stem"], parsed["options"],
            [{"line_text": "A. 夹角为 ，则", "inserts": [(6, 7, "x")]}])
        self.assertEqual(n, 1)
        self.assertEqual(stem, parsed["stem"])
        self.assertEqual(opts[0]["content"], "夹角为 $x$ ，则")

    def test_cross_stem_option_multi_hit_rejected(self) -> None:
        stem, opts, n = ib.backfill_question(
            "夹角为 ，则", [{"key": "A", "content": "夹角为 ，则"}],
            [{"line_text": "夹角为 ，则", "inserts": [(3, 4, "x")]}])
        self.assertEqual(n, 0)
        self.assertEqual(stem, "夹角为 ，则")
        self.assertEqual(opts[0]["content"], "夹角为 ，则")

    def test_cross_option_rejected(self) -> None:
        options = [{"key": "A", "content": "夹角为 ，则"},
                   {"key": "B", "content": "夹角为 ，则"}]
        _stem, opts, n = ib.backfill_question(
            "求夹角", options,
            [{"line_text": "A. 夹角为 ，则", "inserts": [(6, 7, "x")]}])
        self.assertEqual(n, 0)
        self.assertEqual([o["content"] for o in opts],
                         ["夹角为 ，则", "夹角为 ，则"])

    def test_option_prefix_variants(self) -> None:
        for label in ["Ａ．", "（B）", "C、", "D)"]:
            line = label + "夹角为 ，则"
            gap = len(label) + 3
            _stem, opts, n = ib.backfill_question(
                "求夹角", [{"key": "A", "content": "夹角为 ，则"}],
                [{"line_text": line, "inserts": [(gap, gap + 1, "x")]}])
            self.assertEqual(n, 1, label)
            self.assertEqual(opts[0]["content"], "夹角为 $x$ ，则", label)

    def test_multiline_option_continuation_hit(self) -> None:
        _stem, opts, n = ib.backfill_question(
            "别的题干", [{"key": "A", "content": "第一行\n夹角为 ，则"}],
            [{"line_text": "夹角为 ，则", "inserts": [(3, 4, "x")]}])
        self.assertEqual(n, 1)
        self.assertEqual(opts[0]["content"], "第一行\n夹角为 $x$ ，则")

    def test_insert_inside_label_rejected(self) -> None:
        _stem, opts, n = ib.backfill_question(
            "求夹角", [{"key": "A", "content": "夹角为 ，则"}],
            [{"line_text": "A. 夹角为 ，则", "inserts": [(1, 1, "x")]}])
        self.assertEqual(n, 0)
        self.assertEqual(opts[0]["content"], "夹角为 ，则")

    def test_option_leading_number_not_stripped(self) -> None:
        _stem, opts, n = ib.backfill_question(
            "求值", [{"key": "A", "content": "1.5"}],
            [{"line_text": "A. 1.5", "inserts": [(5, 5, "x")]}])
        self.assertEqual(n, 1)
        self.assertEqual(opts[0]["content"], "1.$x$5")

    def test_label_merged_into_math_run(self) -> None:
        # 标号与强数学串归一进同一个 $...$：剥标号必须在归一前做。
        parsed = scan_text.parse_scan_text("求值\nA. x= ，则\nB. 直角")
        _stem, opts, n = ib.backfill_question(
            parsed["stem"], parsed["options"],
            [{"line_text": "A. x= ，则", "inserts": [(5, 6, "1")]}])
        self.assertEqual(n, 1)
        self.assertEqual(opts[0]["content"], "$x=$ $1$ ，则")

    def test_boundary_gap_maps_to_content_head(self) -> None:
        # 首个公式紧贴标号尾空白：缝跨解析边界，平移到内容头。
        parsed = scan_text.parse_scan_text("题\nA． 的图象关于点 对称\nB． 直角")
        _stem, opts, n = ib.backfill_question(
            parsed["stem"], parsed["options"],
            [{"line_text": "A． 的图象关于点 对称",
              "inserts": [(2, 3, "Y"), (9, 10, "X")]}])
        self.assertEqual(n, 2)
        self.assertEqual(opts[0]["content"], "$Y$的图象关于点 $X$ 对称")

    def test_label_gap_poisons_group(self) -> None:
        parsed = scan_text.parse_scan_text("题\nA． 的图象关于点 对称\nB． 直角")
        _stem, opts, n = ib.backfill_question(
            parsed["stem"], parsed["options"],
            [{"line_text": "A． 的图象关于点 对称",
              "inserts": [(1, 1, "Z"), (9, 10, "X")]}])
        self.assertEqual(n, 0)
        self.assertEqual(opts[0]["content"], "的图象关于点 对称")


class FakeTextpage:
    def __init__(self, chars):
        self.chars = chars

    def count_chars(self) -> int:
        return len(self.chars)

    def get_text_range(self, index: int, count: int = 1) -> str:
        return "".join(char for char, _box in self.chars[index:index + count])

    def get_charbox(self, index: int):
        return self.chars[index][1]

    def close(self) -> None:
        pass


class FakePage:
    def __init__(self, chars):
        self.chars = chars

    def get_size(self):
        return PAGE_W, PAGE_H

    def get_textpage(self):
        return FakeTextpage(self.chars)

    def close(self) -> None:
        pass


def _chars_for(text: str, left0: float = 150.0, bottom: float = 700.0):
    chars = []
    for i, char in enumerate(text):
        chars.append((char, (left0 + i * 10, bottom, left0 + i * 10 + 9, bottom + 12)))
    chars.append(NEWLINE)
    return chars


class PdfTextLinesBoxesTest(unittest.TestCase):
    def test_boxes_align_with_stripped_text(self) -> None:
        chars = _chars_for("夹角为 ，则")
        chars.insert(len(chars) - 1, (" ", (210.0, 700.0, 219.0, 712.0)))
        lines = regions._pdf_text_lines(FakePage(chars), want_boxes=True)
        self.assertEqual(len(lines), 1)
        line = lines[0]
        self.assertEqual(line["text"], "夹角为 ，则")
        self.assertEqual(line["char_boxes"][2], (2, 3, 170.0, 179.0))
        self.assertNotIn(3, [entry[0] for entry in line["char_boxes"]])

    def test_default_off_has_no_boxes(self) -> None:
        lines = regions._pdf_text_lines(FakePage(_chars_for("夹角为 ，则")))
        self.assertNotIn("char_boxes", lines[0])

    def test_missing_glyph_counts_position(self) -> None:
        chars = [("为", (150.0, 700.0, 159.0, 712.0)),
                 ("", (160.0, 700.0, 169.0, 712.0)),
                 ("，", (170.0, 700.0, 179.0, 712.0)),
                 ("则", (180.0, 700.0, 189.0, 712.0)), NEWLINE]
        lines = regions._pdf_text_lines(FakePage(chars), want_boxes=True)
        line = lines[0]
        self.assertEqual(line["text"], "为 ，则")
        self.assertEqual(line["char_boxes"][-1], (3, 4, 180.0, 189.0))


class AnchorSpansTest(unittest.TestCase):
    def _span(self, img_pt) -> dict:
        origin_x, origin_y = 50.0, 25.0
        factor = 300 / 72.0
        left, bottom, right, top = img_pt
        return {"bbox": [(left - origin_x) * factor, ((PAGE_H - top) - origin_y) * factor,
                         (right - left) * factor, (top - bottom) * factor],
                "text": "", "latex": "", "origin": "inline_bitmap"}

    def test_roundtrip_finds_gap(self) -> None:
        chars = _chars_for("夹角为 ，则")
        pages = [{"page": 1, "width": PIXEL_W, "height": PIXEL_H,
                  "regions": [dict(REGION, pending_id="p1")]}]
        span = self._span((179.5, 701.0, 189.5, 711.0))
        fake_doc = mock.MagicMock()
        fake_doc.__getitem__ = mock.Mock(return_value=FakePage(chars))
        with mock.patch("pypdfium2.PdfDocument", return_value=fake_doc):
            anchors = ib.anchor_spans({"id": "p1"}, pages, b"%PDF", [span])
        self.assertEqual(anchors, [{"line_text": "夹角为 ，则", "start": 3, "end": 4}])

    def test_no_region_returns_none(self) -> None:
        pages = [{"page": 1, "width": PIXEL_W, "height": PIXEL_H, "regions": []}]
        span = self._span((179.5, 701.0, 189.5, 711.0))
        self.assertEqual(ib.anchor_spans({"id": "p1"}, pages, b"%PDF", [span]), [None])


class RunComboTest(unittest.TestCase):
    def _run(self, spans, outcomes, anchors, enable=True, options=None,
             stem="夹角为 ，则"):
        item = {"id": "p1", "page_no": 1,
                "question": {"stem": stem, "extensions": {}}}
        if options is not None:
            item["question"]["options"] = options
        saved = []

        def save_back(_item, document, _batch, _origin):
            saved.append(document)
            return True

        entry = {"state": "ready", "enabled": True, "name": "PP-M",
                 "plan_recognize": ["formula_pp_m"]}
        route_dict = {}
        dispatch = mock.AsyncMock(side_effect=outcomes)
        with mock.patch("app.core.ingest.registry.entry_state", return_value=entry), \
                mock.patch.object(formula, "discover_spans", return_value=spans), \
                mock.patch.object(formula, "dispatch", dispatch), \
                mock.patch.object(formula, "crop_png", return_value=b"crop"), \
                mock.patch.object(formula.recognize_shared, "item_image_bytes",
                                  return_value=b"png"), \
                mock.patch.object(formula.recognize_shared, "save_back",
                                  side_effect=save_back), \
                mock.patch.object(ib, "anchor_spans", return_value=anchors), \
                mock.patch.object(ib, "ENABLE_INLINE_BACKFILL", enable):
            result = asyncio.run(formula.run_combo(
                "b1", [item], [0], "formula_pp_m", route_dict, None, [], b"%PDF"))
        return result, saved, route_dict

    def _span(self, x=0.0):
        return {"bbox": [x, 0.0, 20.0, 20.0], "text": "", "latex": "",
                "origin": "inline_bitmap"}

    def test_backfill_success(self) -> None:
        result, saved, _route = self._run(
            [self._span()], [{"ok": True, "latex": r"30^\circ"}],
            [{"line_text": "夹角为 ，则", "start": 3, "end": 4}])
        self.assertEqual(result["backfilled"], 1)
        self.assertEqual(result["filled"], 1)
        self.assertEqual(saved[0]["stem"], "夹角为 $30^\\circ$ ，则")
        self.assertNotIn("formula_pending",
                         saved[0]["extensions"].get(formula.EDITOR_NS, {}))

    def test_partial_backfill_keeps_pending_flag(self) -> None:
        result, saved, route_dict = self._run(
            [self._span(), self._span(30.0)],
            [{"ok": True, "latex": "a"}, {"ok": True, "latex": "b"}],
            [{"line_text": "夹角为 ，则", "start": 3, "end": 4}, None])
        self.assertEqual(result["backfilled"], 1)
        self.assertEqual(result["inline_pending"], 1)
        self.assertTrue(saved[0]["extensions"][formula.EDITOR_NS]["formula_pending"])
        self.assertIn("识别·行内回填",
                      [entry["step"] for entry in route_dict.get("failures", [])])

    def test_recognition_failure_keeps_old_pending(self) -> None:
        result, saved, _route = self._run(
            [self._span()], [{"ok": False, "detail": "没认出"}], [None])
        self.assertEqual(result["backfilled"], 0)
        self.assertEqual(result["pending_marks"], 1)
        self.assertEqual(saved[0]["stem"], "夹角为 ，则")
        self.assertTrue(saved[0]["extensions"][formula.EDITOR_NS]["formula_pending"])

    def test_empty_latex_keeps_old_pending(self) -> None:
        result, saved, _route = self._run(
            [self._span()], [{"ok": True, "latex": ""}], [None])
        self.assertEqual(result["backfilled"], 0)
        self.assertEqual(result["pending_marks"], 1)
        self.assertEqual(saved[0]["stem"], "夹角为 ，则")

    def test_switch_off_restores_old_behavior(self) -> None:
        result, saved, _route = self._run(
            [self._span()], [{"ok": True, "latex": r"30^\circ"}],
            [{"line_text": "夹角为 ，则", "start": 3, "end": 4}], enable=False)
        self.assertEqual(result["backfilled"], 0)
        self.assertEqual(result["pending_marks"], 1)
        self.assertEqual(saved[0]["stem"], "夹角为 ，则")
        self.assertTrue(saved[0]["extensions"][formula.EDITOR_NS]["formula_pending"])

    def test_no_anchor_keeps_old_pending(self) -> None:
        result, saved, _route = self._run(
            [self._span()], [{"ok": True, "latex": "x"}], [None])
        self.assertEqual(result["backfilled"], 0)
        self.assertEqual(result["pending_marks"], 1)
        self.assertEqual(saved[0]["stem"], "夹角为 ，则")

    def test_option_backfill_success(self) -> None:
        options = [{"key": "A", "content": "夹角为 ，则"},
                   {"key": "B", "content": "直角"}]
        result, saved, _route = self._run(
            [self._span()], [{"ok": True, "latex": r"30^\circ"}],
            [{"line_text": "A. 夹角为 ，则", "start": 6, "end": 7}],
            options=options, stem="求夹角")
        self.assertEqual(result["backfilled"], 1)
        self.assertEqual(result["filled"], 1)
        self.assertEqual(saved[0]["stem"], "求夹角")
        self.assertEqual(saved[0]["options"][0]["content"],
                         "夹角为 $30^\\circ$ ，则")
        self.assertEqual(saved[0]["options"][1]["content"], "直角")
        self.assertNotIn("formula_pending",
                         saved[0]["extensions"].get(formula.EDITOR_NS, {}))

    def test_option_partial_backfill_keeps_pending(self) -> None:
        options = [{"key": "A", "content": "夹角为 ，则"},
                   {"key": "B", "content": "直角"}]
        result, saved, route_dict = self._run(
            [self._span(), self._span(30.0)],
            [{"ok": True, "latex": "a"}, {"ok": True, "latex": "b"}],
            [{"line_text": "A. 夹角为 ，则", "start": 6, "end": 7}, None],
            options=options, stem="求夹角")
        self.assertEqual(result["backfilled"], 1)
        self.assertEqual(result["inline_pending"], 1)
        self.assertEqual(saved[0]["options"][0]["content"], "夹角为 $a$ ，则")
        self.assertTrue(saved[0]["extensions"][formula.EDITOR_NS]["formula_pending"])
        self.assertIn("识别·行内回填",
                      [entry["step"] for entry in route_dict.get("failures", [])])

    def test_switch_off_options_untouched(self) -> None:
        options = [{"key": "A", "content": "夹角为 ，则"},
                   {"key": "B", "content": "直角"}]
        result, saved, _route = self._run(
            [self._span()], [{"ok": True, "latex": r"30^\circ"}],
            [{"line_text": "A. 夹角为 ，则", "start": 6, "end": 7}],
            enable=False, options=options, stem="求夹角")
        self.assertEqual(result["backfilled"], 0)
        self.assertEqual(result["pending_marks"], 1)
        self.assertEqual(saved[0]["stem"], "求夹角")
        self.assertEqual(saved[0]["options"], options)
        self.assertTrue(saved[0]["extensions"][formula.EDITOR_NS]["formula_pending"])


class LedgerStatsTest(unittest.TestCase):
    def test_backfill_summary_lines(self) -> None:
        ledger = route.new_ledger()
        route.ledger_stats(ledger, "I3.pdf",
                           {"stats": {"total": 2, "bad": 0},
                            "backfill": {"filled": 3, "pending": 1}})
        texts = [entry["text"] for entry in ledger["progress"]]
        self.assertIn("I3.pdf 3 处行内公式已原位回填", texts)
        self.assertIn("I3.pdf 1 道题行内公式留待核（无锚点或未认出）", texts)

    def test_no_backfill_key_no_lines(self) -> None:
        ledger = route.new_ledger()
        route.ledger_stats(ledger, "A2.pdf", {"stats": {"total": 2, "bad": 0}})
        self.assertEqual(len(ledger["progress"]), 1)


if __name__ == "__main__":
    unittest.main()