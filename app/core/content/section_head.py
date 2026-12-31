from __future__ import annotations
import re
from typing import Any
__all__ = [
    "SECTION_KINDS",
    "is_section_head",
    "section_kind",
    "strip_section_heads", ]
SECTION_KINDS = {
    "单项选择题": "single_choice", "单项选择": "single_choice",
    "多项选择题": "multiple_choice", "多项选择": "multiple_choice",
    "不定项选择题": "multiple_choice", "不定项选择": "multiple_choice",
    "单选题": "single_choice", "单选": "single_choice",
    "多选题": "multiple_choice", "多选": "multiple_choice",
    "选择题": "single_choice", "选择": "single_choice",
    "填空题": "fill_blank", "填空": "fill_blank",
    "解答题": "solution", "解答": "solution",
    "证明题": "proof", "证明": "proof", }
_SPACE = r"[ \t\u3000\u00a0]*"
_SECTION_HEAD = re.compile(
    r"^" + _SPACE + r"(?:#{1,6}" + _SPACE + r")?"
    r"[一二三四五六七八九十]{1,2}" + _SPACE + r"[、.．]" + _SPACE +
    r"(?P<kind>单项选择题|单项选择|多项选择题|多项选择|不定项选择题|不定项选择"
    r"|单选题|单选|多选题|多选|选择题|选择|填空题|填空|解答题|解答|证明题|证明)"
    r"(?![\u4e00-\u9fff])")
_SECTION_TAIL = re.compile(_SPACE + r"[：:]?" + _SPACE + r"[^\n]*?[.。；;]")
_SECTION_NOTE = re.compile(
    r"^[ \t]*(?:在每小题给出的|只有一项|有多项符合|全部选对|部分选对|有选错|"
    r"解答应写出|证明过程|演算步骤|本题共|每小题)")
def is_section_head(text: Any) -> bool:
    return bool(_SECTION_HEAD.match(str(text or "")))
def _strip_section_line(text: str) -> tuple[str, str]:
    match = _SECTION_HEAD.match(text)
    if match is None:
        return text, ""
    kind = SECTION_KINDS[match.group("kind")]
    rest = text[match.end():]
    rest = rest.lstrip(" \t\u3000\u00a0")
    if rest[:1] in ("：", ":"):
        tail = _SECTION_TAIL.match(rest)
        if tail is not None:
            rest = rest[tail.end():]
        else:  # 说明被截断在行尾：这一行整行都是标题
            rest = rest[rest.find("\n"):] if "\n" in rest else ""
    rest = rest.lstrip(" \t")
    while rest.startswith("\n"):
        rest = rest[1:].lstrip(" \t")
    while _SECTION_NOTE.match(rest):
        end = rest.find("\n")
        rest = "" if end < 0 else rest[end + 1:].lstrip(" \t")
    return rest, kind
def strip_section_heads(text: Any) -> dict[str, Any]:
    source = str(text or "")
    out = source
    kind = ""
    while True:
        rest, found = _strip_section_line(out)
        if not found:
            break
        kind = kind or found
        if not rest.strip():
            break
        out = rest
    return {"text": out, "kind": kind, "changed": out != source}
def section_kind(text: Any) -> str:
    return strip_section_heads(text)["kind"]
