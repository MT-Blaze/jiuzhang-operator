"""卷面大题标题的识别与剥离（纯函数，无 IO）。

「三、填空题：本题共 3 小题，每小题 5 分，共 15 分.」是卷面的分节导航，不是题干。
扫描卷的题块从标题行起裁，标题就粘在题干最前面；本模块只认**串首/行首**的编号
标题（正文里出现「选择题」三个字不碰），把标题与分值说明一起剥掉，并把题型交回
调用方——信息进 type，一个字都不留在 stem 里。

识别出口（question_text.clean_recognized_text）与落库收口
（question_text.finalize_answer_slots）共用这一份；插件经
jzo_plugin_sdk.content.question_text 门面取到同一实现，不许再抄一份正则表。
"""

from __future__ import annotations

import re
from typing import Any

__all__ = [
    "SECTION_KINDS",
    "is_section_head",
    "section_kind",
    "strip_section_heads",
]

# 标题词 → 契约题型；「解答题」按解答收，「证明题」按证明收。
# 短写法（不带「题」）与全角空格在扫描卷/Word 里都常见，同一张表收口。
SECTION_KINDS = {
    "单项选择题": "single_choice", "单项选择": "single_choice",
    "多项选择题": "multiple_choice", "多项选择": "multiple_choice",
    "不定项选择题": "multiple_choice", "不定项选择": "multiple_choice",
    "单选题": "single_choice", "单选": "single_choice",
    "多选题": "multiple_choice", "多选": "multiple_choice",
    "选择题": "single_choice", "选择": "single_choice",
    "填空题": "fill_blank", "填空": "fill_blank",
    "解答题": "solution", "解答": "solution",
    "证明题": "proof", "证明": "proof",
}
# 行首与标题词之间的空白：半角、全角、不换行空格都算。
_SPACE = r"[ \t\u3000\u00a0]*"
# 标题词后面紧跟汉字的是正文（「一、选择题的解法…」），不是标题，整段不动。
# 长词在前，避免「单项选择题」被「单项选择」抢先只吃一半。
_SECTION_HEAD = re.compile(
    r"^" + _SPACE + r"(?:#{1,6}" + _SPACE + r")?"
    r"[一二三四五六七八九十]{1,2}" + _SPACE + r"[、.．]" + _SPACE +
    r"(?P<kind>单项选择题|单项选择|多项选择题|多项选择|不定项选择题|不定项选择"
    r"|单选题|单选|多选题|多选|选择题|选择|填空题|填空|解答题|解答|证明题|证明)"
    r"(?![\u4e00-\u9fff])")
# 标题后的分值说明一直吃到第一个句末标点：后面跟题号、正文或行尾都算说明结束。
_SECTION_TAIL = re.compile(_SPACE + r"[：:]?" + _SPACE + r"[^\n]*?[.。；;]")
# 标题下面另起一行的作答说明：同属标题，不属题干。
_SECTION_NOTE = re.compile(
    r"^[ \t]*(?:在每小题给出的|只有一项|有多项符合|全部选对|部分选对|有选错|"
    r"解答应写出|证明过程|演算步骤|本题共|每小题)")


def is_section_head(text: Any) -> bool:
    """这行是不是卷面大题标题（只判前缀，不改文本）。"""
    return bool(_SECTION_HEAD.match(str(text or "")))


def _strip_section_line(text: str) -> tuple[str, str]:
    """剥掉串首的一条大题标题（含分值说明与紧随其后的作答说明）。"""
    match = _SECTION_HEAD.match(text)
    if match is None:
        return text, ""
    kind = SECTION_KINDS[match.group("kind")]
    rest = text[match.end():]
    # 标题词与冒号之间可能隔着全角/半角空格（「单项选择题　：本题共…」）。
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
    """剥除题干开头的卷面大题标题，返回 {text, kind, changed}。

    kind 是标题推断出的题型（契约五型）：标题被剥掉后信息落在题型上，
    题干里一个字都不留。整段只有标题时原样保留（契约要求题干非空），
    等人工重新识别——绝不把题干清成空串。重复调用逐字不变。
    """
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
    """题干开头的大题标题推断出的题型；没有标题回空串。"""
    return strip_section_heads(text)["kind"]
