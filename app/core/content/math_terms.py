"""数学项拆分与裸坐标识别（纯函数，无 IO）。

只处理**没有公式定界符**的普通数学片段：

- 顶层并列的简单数学项按逗号拆开（``A, C, C_1, A_1``），由调用方逐项包
  ``$...$`` 并用中文逗号连接；
- 坐标 ``(1,2)``、``(-1,3/2)``、``(0,0)`` 整段识别，括号内的逗号保留；
  全角/混排源经 NFKC 折成半角坐标；
- 公式末尾的 ASCII 句读移出公式并折成全角，避免 ``$y.$`` 这类吞标点；
- 函数参数 ``f(x,y)``、集合 ``\\{1,2\\}``、区间 ``[0,1]`` 里的逗号不在顶层，
  一律不拆；认不准就不动。
"""

from __future__ import annotations

import unicodedata
from typing import Iterator

_OPEN = {"(": ")", "[": "]", "{": "}"}
_CLOSE = frozenset(_OPEN.values())
_TERM_EXTRA = frozenset("_^{}'′")
_COORD_EXTRA = frozenset("+-*/.^_'{}")
# 区间：左右括号可以不同，内部只允许两个简单端点；∞/希腊字母按数学端点处理。
_INTERVAL_OPEN = {"(": ")", "[": "]"}
_INTERVAL_CLOSE = frozenset(")]")
_INTERVAL_EXTRA = frozenset("+-*/.^_'{}∞")
# 坐标源文本里的全角括号/逗号/数字先经 NFKC 折回半角，再按同一口径识别。
_COORD_OPEN = {"(": ")", "（": "）"}
# 公式末尾的句读：留在公式外，正文里用全角。
_SENTENCE_TAIL = {",": "，", ".": "。", ":": "：", ";": "；", "?": "？",
                  "!": "！"}


def _top_level_commas(text: str) -> Iterator[int]:
    """返回不在任何括号组内的半角逗号下标；``\\,`` 这类转义逗号跳过。"""
    depth = 0
    for index, char in enumerate(text):
        if char in _OPEN:
            depth += 1
        elif char in _CLOSE:
            depth = max(0, depth - 1)
        elif char == "," and depth == 0 and not (
                index > 0 and text[index - 1] == "\\"):
            yield index


def _parts(text: str) -> list[str] | None:
    cuts = list(_top_level_commas(text))
    if not cuts:
        return None
    bounds = [-1, *cuts, len(text)]
    parts = [text[bounds[i] + 1:bounds[i + 1]].strip()
             for i in range(len(bounds) - 1)]
    if len(parts) < 2 or any(not part for part in parts):
        return None
    return parts


def _is_simple_term(part: str) -> bool:
    """单个点/变量项：字母或希腊字母开头，可带数字、上下标与撇号。"""
    if not part or any(char.isspace() for char in part):
        return False
    if part.count("{") != part.count("}"):
        return False
    has_letter = False
    for char in part:
        if "\u4e00" <= char <= "\u9fff":
            return False
        if char.isdigit() or char in _TERM_EXTRA:
            continue
        if char.isalpha():
            has_letter = True
            continue
        return False
    return has_letter


def _is_ascii_coordinate(text: str) -> bool:
    """半角口径的裸坐标判定：外层圆括号、至少两个分量、至少一个数字。

    括号内不允许再套括号。``(1)`` 不算，``[1,2]`` 也不算。
    """
    core = text.strip()
    if len(core) < 5 or core[0] != "(" or core[-1] != ")":
        return False
    inner = core[1:-1]
    if any(char in "()[]" for char in inner):
        return False
    if not any(char.isdigit() for char in inner):
        return False
    parts = _parts(inner)
    if not parts:
        return False
    for part in parts:
        if any(char.isspace() for char in part):
            return False
        if any(char in "$\\" for char in part):
            return False
        for char in part:
            if "\u4e00" <= char <= "\u9fff":
                return False
            if char.isalnum() or char in _COORD_EXTRA:
                continue
            return False
    return True


def normalize_coordinate(text: str) -> str | None:
    """把坐标源文本规范成半角 ``(1,2)``；不是坐标返回 None。

    ``（1，2）``、``(1，2)`` 这类全角/混排源都先折回半角再判定，保证进公式的
    坐标内部分隔符与源码字形一致，且始终是 ASCII 逗号。
    """
    if not isinstance(text, str):
        return None
    folded = unicodedata.normalize("NFKC", text).strip()
    return folded if _is_ascii_coordinate(folded) else None


def is_bare_coordinate(text: str) -> bool:
    """整段是否为一个裸坐标（允许全角/半角括号与逗号混排）。"""
    return normalize_coordinate(text) is not None


def _is_interval_part(part: str) -> bool:
    """区间端点：非空、无空白、无中文，只由数字/字母/∞ 与常见数学符号组成。"""
    if not part or any(char.isspace() for char in part):
        return False
    if part.count("{") != part.count("}"):
        return False
    has_value = False
    for char in part:
        if "\u4e00" <= char <= "\u9fff":
            return False
        if char.isalnum() or char in _INTERVAL_EXTRA:
            has_value = has_value or char.isalnum() or char == "∞"
            continue
        return False
    return has_value


def _is_ascii_interval(text: str) -> bool:
    """半角口径的裸区间判定：外层是 ``()`` / ``[]`` 混搭，内部恰好两个端点。"""
    core = text.strip()
    if len(core) < 5 or core[0] not in _INTERVAL_OPEN:
        return False
    if core[-1] not in _INTERVAL_CLOSE:
        return False
    inner = core[1:-1]
    if any(char in "()[]" for char in inner):
        return False
    if "$" in inner or "\\" in inner:
        return False
    if not any(char.isdigit() or char == "∞" for char in inner):
        return False
    parts = _parts(inner)
    if not parts or len(parts) != 2:
        return False
    return all(_is_interval_part(part) for part in parts)


def normalize_interval(text: str) -> str | None:
    """把区间源文本规范成半角 ``(0,1]`` / ``[0,+∞)``；不是区间返回 None。

    全角括号、全角逗号、Unicode 负号先经 NFKC/替换折回半角；纯数字区间也认，
    例如 ``(0,1]``。认不准（多于两个端点、含中文或反斜杠）一律不动。
    """
    if not isinstance(text, str):
        return None
    folded = unicodedata.normalize("NFKC", text).strip().replace("−", "-")
    return folded if _is_ascii_interval(folded) else None


def is_bare_interval(text: str) -> bool:
    """整段是否为一个裸区间。"""
    return normalize_interval(text) is not None


def _looks_mathy(parts: list[str]) -> bool:
    """整组并列项是否值得成式：有下标/上标/数字等信号，或全是单字母。

    纯英文短语（``Hello, World``）既不满足信号也不全是单字母，原样不动。
    """
    if all(len(part) == 1 and part.isalpha() for part in parts):
        return True
    for part in parts:
        if any(char.isdigit() or char in "_^{}" or not char.isascii()
               for char in part):
            return True
    return False


def split_parallel(text: str) -> list[str] | None:
    """顶层并列的简单数学项：每项都是点/变量或裸坐标才拆，否则返回 None。"""
    parts = _parts(text)
    if not parts or not _looks_mathy(parts):
        return None
    for part in parts:
        if not (_is_simple_term(part) or is_bare_coordinate(part)):
            return None
    return parts


def split_sentence_tail(text: str) -> tuple[str, str]:
    """把公式 run 末尾的句读移出公式，返回 ``(主体, 全角句读)``。

    只拆整个 run 末尾的连续句读；坐标 ``(1,2)`` 内部的逗号、小数 ``1.5``
    的小数点都不在末尾，不受影响。调用方把句读拼在 ``$...$`` 之后。
    """
    index = len(text)
    while index > 0 and text[index - 1] in _SENTENCE_TAIL:
        index -= 1
    if index == len(text):
        return text, ""
    return text[:index], "".join(_SENTENCE_TAIL[char] for char in text[index:])


def coordinate_spans(text: str) -> list[tuple[int, int]]:
    """普通文本里裸坐标的 (起, 止) 列表；全角/半角括号都认。"""
    spans: list[tuple[int, int]] = []
    index = 0
    length = len(text)
    while index < length:
        start = next((pos for pos in range(index, length)
                      if text[pos] in _COORD_OPEN), -1)
        if start < 0:
            break
        end = text.find(_COORD_OPEN[text[start]], start + 1)
        if end < 0:
            break
        candidate = text[start:end + 1]
        if is_bare_coordinate(candidate):
            spans.append((start, end + 1))
            index = end + 1
        else:
            index = start + 1
    return spans


def wrap_coordinates(text: str) -> str:
    """把普通文本里的裸坐标逐段包成 ``$...$``；其余字符原样。"""
    spans = coordinate_spans(text)
    if not spans:
        return text
    pieces: list[str] = []
    cursor = 0
    for start, end in spans:
        pieces.append(text[cursor:start])
        pieces.append("$" + normalize_coordinate(text[start:end]) + "$")
        cursor = end
    pieces.append(text[cursor:])
    return "".join(pieces)


def interval_spans(text: str) -> list[tuple[int, int]]:
    """普通文本里裸区间的 (起, 止) 列表；全角/半角、左右括号混搭都认。"""
    spans: list[tuple[int, int]] = []
    index = 0
    length = len(text)
    while index < length:
        start = next((pos for pos in range(index, length)
                      if text[pos] in ("(", "（", "[", "【")), -1)
        if start < 0:
            break
        close = ")" if text[start] in ("(", "（") else "]"
        end = next((pos for pos in range(start + 1, length)
                    if text[pos] in (close, ")", "）", "]", "】")), -1)
        if end < 0:
            break
        candidate = text[start:end + 1]
        if normalize_interval(candidate):
            spans.append((start, end + 1))
            index = end + 1
        else:
            index = start + 1
    return spans


__all__ = ["is_bare_coordinate", "normalize_coordinate", "split_sentence_tail",
           "split_parallel", "coordinate_spans", "wrap_coordinates",
           "is_bare_interval", "normalize_interval", "interval_spans"]
