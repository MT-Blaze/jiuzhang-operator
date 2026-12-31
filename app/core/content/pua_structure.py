from __future__ import annotations
import ctypes
from typing import Any
ENABLE_PUA_STRUCTURE = True
_PM_EXTRA = "PMExtra"
_MIRRORED_FAMILIES = {_PM_EXTRA}
_HAT_KEYS = {("SymbolMT", 0xF0D9), ("MT-Extra", 0xF0D9), (_PM_EXTRA, 0xF027)}
_OVERLINE_KEYS = {(_PM_EXTRA, 0xF026), (_PM_EXTRA, 0xF0DC)}
_MIRROR_DELIMITERS: dict[int, tuple[str, str]] = {
    0xF0CB: ("(", ")"),
    0xF0EE: ("(", ")"),
    0xF0E4: ("{", "}"), }
DEFERRED_CODES = {
    "SymbolMT": (0xF0EC, 0xF0ED, 0xF0EE, 0xF0EF),
    "KingsoftSign": (0xF0E6, 0xF0E7, 0xF0E8, 0xF0E9, 0xF0EA, 0xF0EB,
                     0xF0EC, 0xF0ED, 0xF0EE, 0xF0EF, 0xF0F6, 0xF0F7,
                     0xF0F8, 0xF0F9, 0xF0FA, 0xF0FB),
    _PM_EXTRA: (0xF0E0, 0xF0E1, 0xF0E2, 0xF0E8, 0xF0E9, 0xF0EA), }
_ABOVE_OPERAND_PT = 6.0
_ZERO_WIDTH_PT = 0.05
def _symbols() -> Any:
    from app.core.content import pua_symbols
    return pua_symbols
def mirror_target(family: str, code: int, matrix_a: float | None) -> str | None:
    if family not in _MIRRORED_FAMILIES or not matrix_a:
        return None
    pair = _MIRROR_DELIMITERS.get(code)
    if pair is None:
        return None
    return pair[1] if matrix_a < 0 else pair[0]
def _matrix_a(textpage: Any, index: int) -> float | None:
    try:
        from pypdfium2 import raw
        matrix = raw.FS_MATRIX()
        if not raw.FPDFText_GetMatrix(textpage.raw, index, ctypes.byref(matrix)):
            return None
        return float(matrix.a)
    except Exception:  # noqa: BLE001 - 矩阵缺席只该让该字原样保留
        return None
def decode_mirrors(
    textpage: Any, items: list[tuple[str, tuple | None, str]],
) -> list[tuple[str, tuple | None, str]]:
    if not ENABLE_PUA_STRUCTURE:
        return items
    ps = _symbols()
    out = list(items)
    for index, (char, box, font) in enumerate(out):
        if not char or not 0xF000 <= ord(char) <= 0xF0FF:
            continue
        target = mirror_target(ps.font_family(font), ord(char),
                               _matrix_a(textpage, index))
        if target is not None:
            out[index] = (target, box, font)
    return out
def _accent_kind(family: str, code: int) -> str:
    if (family, code) in _HAT_KEYS:
        return "hat"
    if (family, code) in _OVERLINE_KEYS:
        return "overline"
    return ""
def _has_operand_above(
    items: list[tuple[str, tuple | None, str]], anchor: int,
    span: tuple[float, float, float, float], skip: set[int],
) -> bool:
    left, _bottom, right, top = span
    for index, (char, box, _font) in enumerate(items):
        if index == anchor or index in skip or box is None:
            continue
        if not char or char in "\r\n" or not char.strip():
            continue
        cl, cb, cr, _ct = box
        if cr < left or cl > right:
            continue
        if top <= cb <= top + _ABOVE_OPERAND_PT:
            return True
    return False
def _consume_zwsp(
    items: list[tuple[str, tuple | None, str]], index: int, skip: set[int],
) -> None:
    for neighbor in (index - 1, index + 1):
        if not 0 <= neighbor < len(items) or items[neighbor][0] != " ":
            continue
        box = items[neighbor][1]
        if box is not None and box[2] - box[0] <= _ZERO_WIDTH_PT:
            skip.add(neighbor)
def bind_accents(
    items: list[tuple[str, tuple | None, str]],
    starts: dict[int, Any], skip: set[int],
) -> None:
    if not ENABLE_PUA_STRUCTURE:
        return
    ps = _symbols()
    for index, (char, box, font) in enumerate(items):
        if box is None or index in skip or index in starts:
            continue
        if not char or not 0xF000 <= ord(char) <= 0xF0FF:
            continue
        kind = _accent_kind(ps.font_family(font), ord(char))
        if not kind:
            continue
        if kind == "overline" and _has_operand_above(items, index, box, skip):
            continue
        run, run_box = ps._base_run(items, index, box, look_ahead=True)
        if run is None or any(i in skip or i in starts for i in run):
            continue
        text = "".join(items[i][0] for i in run)
        if kind == "hat":
            wrapped = (f"$\\hat{{{text}}}$" if len(run) == 1
                       else f"$\\widehat{{{text}}}$")
        else:
            wrapped = f"$\\overline{{{text}}}$"
        starts[run[0]] = ps.ArrowRun(wrapped, run_box)
        skip.add(index)
        skip.update(run[1:])
        _consume_zwsp(items, index, skip)
