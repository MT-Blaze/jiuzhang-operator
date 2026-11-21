# -*- coding: utf-8 -*-
"""数学符号字体私有区「结构件」解码层（#PUA-STRUCT）。

字符映射表只能做单码 → 单字；本模块处理单码对不上单字的三类结构件：
①镜像括号/花括号——同一码左右互镜，靠字形文本矩阵 a 的符号判朝向；
②帽子/上划线重音——字形浮在基字符上方，靠坐标绑定到下方字母或字母串；
③括号拆件——多行上下拼成一个大括号，本层暂不组装（见 DEFERRED_CODES）。

几何口径复用 pua_symbols 的 `_base_run` 与同组常量，不另抄一份。整块可下架：
把 `ENABLE_PUA_STRUCTURE` 置 False 即整体回退旧行为；删本文件并还原
pua_symbols.page_chars / bind_vector_arrows 两处接线亦可。
"""

from __future__ import annotations

import ctypes
from typing import Any

# 一处开关：False 即整体回退旧行为（不读矩阵、不绑帽子/上划线、不认 PMExtra 箭头）。
ENABLE_PUA_STRUCTURE = True

_PM_EXTRA = "PMExtra"
_MIRRORED_FAMILIES = {_PM_EXTRA}
_HAT_KEYS = {("SymbolMT", 0xF0D9), ("MT-Extra", 0xF0D9), (_PM_EXTRA, 0xF027)}
_OVERLINE_KEYS = {(_PM_EXTRA, 0xF026), (_PM_EXTRA, 0xF0DC)}

# 完整单字形左右互镜：码位 → (a>0 渲染, a<0 渲染)。600dpi 目检实证：
# F0CB/F0EE 正像 (、镜像 )；F0E4 正像 {、镜像 }。a==0 或读不到矩阵一律不猜。
_MIRROR_DELIMITERS: dict[int, tuple[str, str]] = {
    0xF0CB: ("(", ")"),
    0xF0EE: ("(", ")"),
    0xF0E4: ("{", "}"),
}

# 括号拆件：上下钩/中尖/延长杆，需跨行组装；几何侦查证明拆件在文本流里
# 被换行与正文隔开（A2 左花括号五件夹三行、A3 花括号件在内容之后），
# 行式输出无法可靠圈出括号内容，故意原样保留，留待专门的结构组装卡。
DEFERRED_CODES = {
    "SymbolMT": (0xF0EC, 0xF0ED, 0xF0EE, 0xF0EF),
    "KingsoftSign": (0xF0E6, 0xF0E7, 0xF0E8, 0xF0E9, 0xF0EA, 0xF0EB,
                     0xF0EC, 0xF0ED, 0xF0EE, 0xF0EF, 0xF0F6, 0xF0F7,
                     0xF0F8, 0xF0F9, 0xF0FA, 0xF0FB),
    _PM_EXTRA: (0xF0E0, 0xF0E1, 0xF0E2, 0xF0E8, 0xF0E9, 0xF0EA),
}

# 上划线字形下方紧挨基字符；若正上方 6pt 内也压着文字，那是分数线/分式，
# 不是 overline（同码 F026 两用），宁可不绑。再上方的正文属于上一行，不算。
_ABOVE_OPERAND_PT = 6.0
_ZERO_WIDTH_PT = 0.05


def _symbols() -> Any:
    """延迟取 pua_symbols，避开两模块顶层循环导入。"""
    from app.core.content import pua_symbols
    return pua_symbols


def mirror_target(family: str, code: int, matrix_a: float | None) -> str | None:
    """镜像码 → 真实朝向字符；矩阵缺失/为零/非镜像族一律交 None（原样保留）。"""
    if family not in _MIRRORED_FAMILIES or not matrix_a:
        return None
    pair = _MIRROR_DELIMITERS.get(code)
    if pair is None:
        return None
    return pair[1] if matrix_a < 0 else pair[0]


def _matrix_a(textpage: Any, index: int) -> float | None:
    """第 index 个字的文本矩阵 a 分量；读不到交 None（按未知朝向处理）。"""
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
    """镜像括号/花括号按矩阵朝向换成正像字符；其余原样。"""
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
    """横杆正上方是否压着文字（分子）：是则它是分数线而非上划线。"""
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
    """吞掉重音旁零宽排版空格，避免换字后多出一个空格。"""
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
    """帽子/上划线按坐标绑到下方基字符 run，就地并入 starts/skip。

    与箭头层共用 `_base_run` 的基字符判定；无基字符、基字符已被别层消费、
    或横杆上方另有文字（分数线）时一律不绑，原样保留。
    """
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
