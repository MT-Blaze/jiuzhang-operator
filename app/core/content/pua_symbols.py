from __future__ import annotations
import ctypes
import math
from dataclasses import dataclass
from typing import Any, Callable
from app.core.content import pua_structure
__all__ = ["MATH_TYPE_SYMBOLS", "ArrowRun", "bind_vector_arrows", "font_family",
           "map_char", "map_text", "page_chars", "read_char"]
SYMBOL_MT = "SymbolMT"
MT_EXTRA = "MT-Extra"
KINGSOFT_EXTRA = "KingsoftExtra"
KINGSOFT_SIGN = "KingsoftSign"
PM_EXTRA = "PMExtra"
_FONT_NAME_BYTES = 256
MATH_TYPE_SYMBOLS: dict[tuple[str, int], str | None] = {
    (SYMBOL_MT, 0xF022): "\u2200",  # ∀
    (SYMBOL_MT, 0xF024): "\u2203",  # ∃
    (SYMBOL_MT, 0xF028): "\u0028",  # (
    (SYMBOL_MT, 0xF029): "\u0029",  # )
    (SYMBOL_MT, 0xF02A): "\u2217",  # ∗（N* 星号）
    (SYMBOL_MT, 0xF02B): "\u002B",  # +
    (SYMBOL_MT, 0xF02D): "\u2212",  # −
    (SYMBOL_MT, 0xF03C): "\u003C",  # <
    (SYMBOL_MT, 0xF03D): "\u003D",  # =
    (SYMBOL_MT, 0xF03E): "\u003E",  # >
    (SYMBOL_MT, 0xF044): "\u0394",  # Δ
    (SYMBOL_MT, 0xF05C): "\u2234",  # ∴
    (SYMBOL_MT, 0xF05E): "\u22A5",  # ⊥
    (SYMBOL_MT, 0xF061): "\u03B1",  # α
    (SYMBOL_MT, 0xF062): "\u03B2",  # β
    (SYMBOL_MT, 0xF063): "\u03C7",  # χ
    (SYMBOL_MT, 0xF070): "\u03C0",  # π
    (SYMBOL_MT, 0xF071): "\u03B8",  # θ
    (SYMBOL_MT, 0xF077): "\u03C9",  # ω
    (SYMBOL_MT, 0xF07B): "\u007B",  # {
    (SYMBOL_MT, 0xF07D): "\u007D",  # }
    (SYMBOL_MT, 0xF0A2): "\u2032",  # ′
    (SYMBOL_MT, 0xF0A3): "\u2264",  # ≤
    (SYMBOL_MT, 0xF0A5): "\u221E",  # ∞
    (SYMBOL_MT, 0xF0B0): "\u00B0",  # °
    (SYMBOL_MT, 0xF0B3): "\u2265",  # ≥
    (SYMBOL_MT, 0xF0B4): "\u00D7",  # ×
    (SYMBOL_MT, 0xF0B9): "\u2260",  # ≠
    (SYMBOL_MT, 0xF0BB): "\u2248",  # ≈
    (SYMBOL_MT, 0xF0CC): "\u2282",  # ⊂
    (SYMBOL_MT, 0xF0CD): "\u2286",  # ⊆
    (SYMBOL_MT, 0xF0CE): "\u2208",  # ∈
    (SYMBOL_MT, 0xF0CF): "\u2209",  # ∉
    (SYMBOL_MT, 0xF0D0): "\u2220",  # ∠
    (SYMBOL_MT, 0xF0D7): "\u22C5",  # ⋅
    (SYMBOL_MT, 0xF0D8): "\u00AC",  # ¬
    (SYMBOL_MT, 0xF0E5): "\u2211",  # ∑
    (MT_EXTRA, 0xF049): "\u2229",   # ∩
    (MT_EXTRA, 0xF04C): "\u22EF",   # ⋯
    (MT_EXTRA, 0xF051): "\u2235",   # ∵
    (MT_EXTRA, 0xF055): "\u222A",   # ∪
    (MT_EXTRA, 0xF072): None,       # 向量箭头重音：由几何绑定层处理，见上
    (KINGSOFT_EXTRA, 0xF04C): "\u22EF",  # ⋯
    (KINGSOFT_EXTRA, 0xF056): "\u25B3",  # △（几何三角形，△AEB）
    (KINGSOFT_SIGN, 0xF024): "\u2203",  # ∃
    (KINGSOFT_SIGN, 0xF028): "\u0028",  # (
    (KINGSOFT_SIGN, 0xF029): "\u0029",  # )
    (KINGSOFT_SIGN, 0xF02B): "\u002B",  # +
    (KINGSOFT_SIGN, 0xF02D): "\u2212",  # −
    (KINGSOFT_SIGN, 0xF03C): "\u003C",  # <
    (KINGSOFT_SIGN, 0xF03D): "\u003D",  # =
    (KINGSOFT_SIGN, 0xF03E): "\u003E",  # >
    (KINGSOFT_SIGN, 0xF05B): "\u005B",  # [
    (KINGSOFT_SIGN, 0xF05C): "\u2234",  # ∴
    (KINGSOFT_SIGN, 0xF05D): "\u005D",  # ]
    (KINGSOFT_SIGN, 0xF05E): "\u22A5",  # ⊥
    (KINGSOFT_SIGN, 0xF061): "\u03B1",  # α
    (KINGSOFT_SIGN, 0xF062): "\u03B2",  # β
    (KINGSOFT_SIGN, 0xF06C): "\u03BB",  # λ
    (KINGSOFT_SIGN, 0xF071): "\u03B8",  # θ
    (KINGSOFT_SIGN, 0xF07B): "\u007B",  # {
    (KINGSOFT_SIGN, 0xF07D): "\u007D",  # }
    (KINGSOFT_SIGN, 0xF07E): "\u223C",  # ∼（B∼f(A,θ) 对应关系）
    (KINGSOFT_SIGN, 0xF0A2): "\u2032",  # ′
    (KINGSOFT_SIGN, 0xF0A3): "\u2264",  # ≤
    (KINGSOFT_SIGN, 0xF0A5): "\u221E",  # ∞
    (KINGSOFT_SIGN, 0xF0AD): "\u2191",  # ↑（单调性表）
    (KINGSOFT_SIGN, 0xF0AF): "\u2193",  # ↓（单调性表）
    (KINGSOFT_SIGN, 0xF0B0): "\u00B0",  # °
    (KINGSOFT_SIGN, 0xF0B3): "\u2265",  # ≥
    (KINGSOFT_SIGN, 0xF0B4): "\u00D7",  # ×
    (KINGSOFT_SIGN, 0xF0B9): "\u2260",  # ≠
    (KINGSOFT_SIGN, 0xF0C7): "\u2229",  # ∩
    (KINGSOFT_SIGN, 0xF0CC): "\u2282",  # ⊂
    (KINGSOFT_SIGN, 0xF0CE): "\u2208",  # ∈
    (KINGSOFT_SIGN, 0xF0D0): "\u2220",  # ∠
    (KINGSOFT_SIGN, 0xF0D7): "\u22C5",  # ⋅
    (KINGSOFT_SIGN, 0xF0DE): "\u21D2",  # ⇒
    (PM_EXTRA, 0xF0B1): "\u2211",       # ∑
    (PM_EXTRA, 0xF0F4): "\u007C",       # |（绝对值/集合分隔竖杆）
}
def font_family(font_name: str | None) -> str:
    name = (font_name or "").lower()
    if "symbolmt" in name:
        return SYMBOL_MT
    if "mt-extra" in name:
        return MT_EXTRA
    if "kingsoftextra" in name:
        return KINGSOFT_EXTRA
    if "kingsoftsign" in name:
        return KINGSOFT_SIGN
    if "pmextra" in name:
        return PM_EXTRA
    return ""
def map_char(char: str, font_name: str | None) -> str:
    if len(char) == 1:
        target = MATH_TYPE_SYMBOLS.get((font_family(font_name), ord(char)))
        if target is not None:
            return target
    return char
def map_text(text: str, font_of_char: Callable[[int], str | None]) -> tuple[str, int]:
    if not text:
        return text, 0
    pieces: list[str] = []
    mapped = 0
    for index, char in enumerate(text):
        new = char
        if "\uF000" <= char <= "\uF0FF":
            new = map_char(char, font_of_char(index))
            if new != char:
                mapped += 1
        pieces.append(new)
    return "".join(pieces), mapped
def read_char(textpage: Any, index: int) -> str:
    char = textpage.get_text_range(index, 1)
    if len(char) != 1 or not "\uF000" <= char <= "\uF0FF":
        return char
    return map_char(char, _font_name(textpage, index))
def _font_name(textpage: Any, index: int) -> str:
    try:
        from pypdfium2 import raw
        obj = raw.FPDFText_GetTextObject(textpage.raw, index)
        font = raw.FPDFTextObj_GetFont(obj) if obj else None
        if not font:
            return ""
        buffer = ctypes.create_string_buffer(_FONT_NAME_BYTES)
        need = int(raw.FPDFFont_GetBaseFontName(font, buffer, _FONT_NAME_BYTES))
        if need > _FONT_NAME_BYTES:
            buffer = ctypes.create_string_buffer(need)
            raw.FPDFFont_GetBaseFontName(font, buffer, need)
        return buffer.value.decode("utf-8", "replace")
    except Exception:  # noqa: BLE001 - 字体名缺席只该让字符原样保留
        return ""
_ARROW_HEAD = "\uf072"
_ARROW_SHAFT = "\uf075"
_PM_ARROW_HEADS = {"\uf029", "\uf097"}
_PM_ARROW_SHAFTS = {"\uf099"}
_SHAFT_Y_TOL_PT = 0.6
_SHAFT_GAP_PT = 2.0
_BASE_GAP_MIN_PT = -0.5
_BASE_GAP_MAX_PT = 6.0
_BASE_COVER_MIN = 0.6
_BASE_LEFT_SLACK = 0.35
_ZERO_WIDTH_PT = 0.05
@dataclass(frozen=True)
class ArrowRun:
    text: str
    box: tuple[float, float, float, float]
def _arrow_family(font_name: str | None) -> str:
    name = (font_name or "").lower()
    if "mt-extra" in name:
        return MT_EXTRA
    if "kingsoftextra" in name:
        return KINGSOFT_EXTRA
    if "pmextra" in name:
        return PM_EXTRA
    return ""
def _arrow_heads(font_name: str | None) -> set[str]:
    if (_arrow_family(font_name) == PM_EXTRA
            and pua_structure.ENABLE_PUA_STRUCTURE):
        return _PM_ARROW_HEADS
    return {_ARROW_HEAD}
def _arrow_shafts(font_name: str | None) -> set[str]:
    if (_arrow_family(font_name) == PM_EXTRA
            and pua_structure.ENABLE_PUA_STRUCTURE):
        return _PM_ARROW_SHAFTS
    return {_ARROW_SHAFT}
def page_chars(textpage: Any, total: int) -> list[tuple[str, tuple | None, str]]:
    items: list[tuple[str, tuple | None, str]] = []
    for index in range(total):
        char = read_char(textpage, index)
        box = None
        if char not in ("\r", "\n"):
            try:
                values = tuple(float(value) for value in textpage.get_charbox(index))
            except Exception:  # noqa: BLE001 - 单个坏字形跳过，不拖垮整页
                values = ()
            if len(values) == 4 and all(math.isfinite(value) for value in values):
                box = values
        font = _font_name(textpage, index) if "\uf000" <= char <= "\uf0ff" else ""
        items.append((char, box, font))
    return pua_structure.decode_mirrors(textpage, items)
def bind_vector_arrows(
    items: list[tuple[str, tuple | None, str]],
) -> tuple[dict[int, ArrowRun], set[int]]:
    starts: dict[int, ArrowRun] = {}
    skip: set[int] = set()
    claimed: set[int] = set()
    anchors = [index for index, (char, box, font) in enumerate(items)
               if char in _arrow_heads(font) and box is not None
               and _arrow_family(font)]
    for anchor in anchors:
        family = _arrow_family(items[anchor][2])
        left, bottom, right, top = items[anchor][1]
        center_y = (bottom + top) / 2
        arrows = {anchor}
        shafts = [index for index, (char, box, font) in enumerate(items)
                  if char in _arrow_shafts(font) and box is not None
                  and _arrow_family(font) == family and index not in skip]
        grew = True
        while grew:
            grew = False
            for index in shafts:
                if index in arrows:
                    continue
                sl, sb, sr, st = items[index][1]
                if (abs((sb + st) / 2 - center_y) <= _SHAFT_Y_TOL_PT
                        and sr >= left - _SHAFT_GAP_PT and sl <= right):
                    arrows.add(index)
                    left = min(left, sl)
                    bottom = min(bottom, sb)
                    top = max(top, st)
                    grew = True
        run, run_box = _base_run(items, anchor, (left, bottom, right, top))
        if run is None:
            continue
        if all(index in claimed for index in run):
            consumed = arrows | set(run)
        elif any(index in claimed for index in run):
            continue
        else:
            text = "".join(items[index][0] for index in run)
            wrapped = (f"$\\vec{{{text}}}$" if len(run) == 1
                       else f"$\\overrightarrow{{{text}}}$")
            starts[run[0]] = ArrowRun(wrapped, run_box)
            claimed.update(run)
            consumed = arrows | set(run)
        arrow_ids = [index for index in consumed
                     if items[index][0] in {_ARROW_HEAD, _ARROW_SHAFT,
                                            *_PM_ARROW_HEADS, *_PM_ARROW_SHAFTS}]
        for index in arrow_ids:
            for neighbor in (index - 1, index + 1):
                if not 0 <= neighbor < len(items) or items[neighbor][0] != " ":
                    continue
                space_box = items[neighbor][1]
                if space_box is None or space_box[2] - space_box[0] <= _ZERO_WIDTH_PT:
                    consumed.add(neighbor)
        skip.update(consumed - set(starts))
    pua_structure.bind_accents(items, starts, skip)
    return starts, skip
def _base_run(items: list[tuple[str, tuple | None, str]], anchor: int,
              span: tuple[float, float, float, float],
              look_ahead: bool = False) -> tuple[list[int] | None, tuple | None]:
    left, bottom, right, _top = span
    width = right - left
    candidates: list[int] = []
    for index in range(len(items) if look_ahead else anchor):
        if index == anchor:
            continue
        char, box, _font = items[index]
        if box is None or len(char) != 1 or not char.isascii() or not char.isalnum():
            continue
        cl, _cb, cr, ct = box
        if not _BASE_GAP_MIN_PT <= bottom - ct <= _BASE_GAP_MAX_PT:
            continue
        if not left <= (cl + cr) / 2 <= right:
            continue
        candidates.append(index)
    runs: list[list[int]] = []
    for index in candidates:
        if runs and index == runs[-1][-1] + 1:
            runs[-1].append(index)
        else:
            runs.append([index])
    best: list[int] | None = None
    best_width = 0.0
    best_box: tuple | None = None
    for run in runs:
        boxes = [items[index][1] for index in run]
        union_left = min(box[0] for box in boxes)
        union_right = max(box[2] for box in boxes)
        union_width = union_right - union_left
        if (union_width < _BASE_COVER_MIN * width
                or union_left > left + _BASE_LEFT_SLACK * width):
            continue
        if union_width > best_width:
            best = run
            best_width = union_width
            best_box = (union_left, min(box[1] for box in boxes),
                        union_right, max(box[3] for box in boxes))
    return best, best_box
