r"""分数套分数逐层落 \cfrac（2026-12-04 主公拍板，台账第 58 条）。

为什么：\frac 在数学段里逐层嵌套时，MathJax 每进一层把字号降一档（同一份配置实测
17.9px → 12.65px → 8.95px，第三层起就看不清）；\cfrac 每层都按 display style 排
（实测三层全是 17.9px），代价是行距变高。**清晰优先，允许撑高行距**，不许为了行距
好看退回 \frac 或斜线写法。

规则（保守，只治「分数套分数」）：

1. **只在数学段内动手**（$...$ / $$...$$），段外正文与 \text{} 等文字组原样——与
   写法字典「只在数学段内按命令切词改写」同一口径。
2. **只改 \frac**。\dfrac 自己就强制 display style、不会缩字号，没有改的理由；
   \tfrac、已经是 \cfrac 的一律不动。
3. **一条分数链整条改**：外层 \frac 的分子或分母里还有分式命令 → 外层改 \cfrac；
   被已经改掉的 \frac 包住的更内层 \frac 一并改。
4. **普通分式不动**：分子分母都没有分式的 \frac 仍按写法字典收敛成 \dfrac；
   \dfrac 里面套一个孤立 \frac 也不整条改（外层本来就大）。
5. **幂等**：\cfrac 不再参与匹配，洗十遍与洗一遍逐字相同。

本模块只做结构判断：无 IO、无数据库、不打印、不联网；写法字典仍只有
latex_style_dict 一份，这里只借它的定界符与成组扫描原语。
"""

from __future__ import annotations

import re

from app.core.content import latex_style_dict as style

__all__ = ["promote", "FRACTION_NAMES"]

# 四种分式命令：认得出谁套着谁，才判得出哪条是「分数链」。
FRACTION_NAMES = frozenset({"frac", "dfrac", "cfrac", "tfrac"})

# 分式命令记号；后面不许紧接字母（\fraction 不算）。
_FRACTION_TOKEN = re.compile(r"\\(?:c|d|t)?frac(?![A-Za-z])")

_FRAC, _CFRAC = "frac", "cfrac"


class _Fraction:
    """一个分式命令在段内的位置：命令起止 + 两个花括号参数区间（读不干净则为 None）。"""

    __slots__ = ("start", "end", "name", "args")

    def __init__(self, start: int, end: int, name: str,
                 args: tuple[tuple[int, int], ...] | None) -> None:
        self.start = start
        self.end = end
        self.name = name
        self.args = args


def _group_end(text: str, start: int) -> int | None:
    """text[start] 是左花括号时返回配对右括号之后的位置；没闭合返回 None（不猜）。"""
    depth = 0
    index = start
    while index < len(text):
        char = text[index]
        if char == "\\":
            index += 2
            continue
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return index + 1
        index += 1
    return None


def _read_two_groups(text: str, start: int) -> tuple[tuple[int, int], ...] | None:
    """读紧跟命令的两个花括号参数区间；少一个或没闭合就返回 None。"""
    args: list[tuple[int, int]] = []
    cursor = start
    for _ in range(2):
        while cursor < len(text) and text[cursor] == " ":
            cursor += 1
        if cursor >= len(text) or text[cursor] != "{":
            return None
        end = _group_end(text, cursor)
        if end is None:
            return None
        args.append((cursor, end))
        cursor = end
    return tuple(args)


def _records(segment: str) -> list[_Fraction]:
    """段内全部分式命令（按出现顺序）；命令名按 read_command 切，参数只认显式花括号。"""
    found: list[_Fraction] = []
    index = 0
    length = len(segment)
    while index < length:
        if segment[index] != "\\":
            index += 1
            continue
        name, tail = style.read_command(segment, index)
        if name is None:
            index = tail
            continue
        if name in FRACTION_NAMES:
            found.append(_Fraction(index, tail, name,
                                  _read_two_groups(segment, tail)))
        index = tail
    return found


def _inside(position: int, spans: list[tuple[int, int]]) -> bool:
    return any(start <= position < end for start, end in spans)


def _contains_fraction(segment: str, start: int, end: int,
                       protected: list[tuple[int, int]]) -> bool:
    r"""参数区间里还有没有分式命令；文字组（\text{} 等）里的不算。"""
    for match in _FRACTION_TOKEN.finditer(segment, start, end):
        if not _inside(match.start(), protected):
            return True
    return False


def _contains(outer: _Fraction, inner: _Fraction) -> bool:
    return any(start <= inner.start < end for start, end in (outer.args or ()))


def _promote_segment(segment: str) -> tuple[str, int]:
    records = _records(segment)
    if not records:
        return segment, 0
    protected = style._protected_spans(segment)  # 同一份「文字组不动」清单，不另抄
    marked: set[int] = set()
    for index, record in enumerate(records):
        if record.name != _FRAC or record.args is None:
            continue
        if _inside(record.start, protected):
            continue
        if any(_contains_fraction(segment, start, end, protected)
               for start, end in record.args):
            marked.add(index)
    # 内层逐层同改：被已改的 \frac 包住的 \frac 也进链，直到不动点。
    changed = bool(marked)
    while changed:
        changed = False
        for index, record in enumerate(records):
            if index in marked or record.name != _FRAC:
                continue
            if _inside(record.start, protected):
                continue
            if any(_contains(records[other], record) for other in marked):
                marked.add(index)
                changed = True
    if not marked:
        return segment, 0
    pieces: list[str] = []
    cursor = 0
    for index in sorted(marked):
        record = records[index]
        pieces.append(segment[cursor:record.start])
        pieces.append("\\cfrac")
        cursor = record.end
    pieces.append(segment[cursor:])
    return "".join(pieces), len(marked)


def promote(text: str) -> str:
    r"""把数学段里的「分数链」逐层改成 \cfrac；段外与普通分式原样返回。

    幂等：改完的 \cfrac 不再匹配，第二次调用返回同一个字符串。
    """
    if not isinstance(text, str) or "frac" not in text:
        return text if isinstance(text, str) else ""
    pieces: list[str] = []
    cursor = 0
    for start, end, _unclosed in style.math_spans(text):
        promoted, hits = _promote_segment(text[start:end])
        if hits:
            pieces.append(text[cursor:start])
            pieces.append(promoted)
            cursor = end
    pieces.append(text[cursor:])
    return "".join(pieces)
