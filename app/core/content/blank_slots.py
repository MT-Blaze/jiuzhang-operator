"""空位识别与归一：全仓唯一一份「数空 / 洗空」口径（纯函数，无 IO）。

识别的空位形态（每种都只算一个空）：

- ``\\fillin`` / ``\\fillin*`` / ``\\fillin[提示]`` / ``\\fillin{}``
- ``\\blank``
- ``\\underline{}``、``\\underline{\\quad}``、``\\underline{\\hspace{2em}}``、
  ``\\underline{\\phantom{}}``、``\\underline{\\text{ }}``、``\\underline{~}``
- 空括号 ``（ ）`` / ``( )`` 与 ``\\left(\\right)``
- 连续下划线 ``__``、全角 ``＿＿``、MinerU 转义 ``\\_\\_\\_\\_``
- 数学段外的孤立单下划线 ``_``（``填 _ 处``）

裸 ``_`` 只在数学段外、且后面不是标识符/花括号/反斜杠时才算空位：
``$z _ { 1 }$``、``$R_+$``、``$R_{+}$`` 一律不命中。数学段内的空位在改写时会
拆开 ``$...$``，保证输出永远不是 ``$\\fillin$``——作答位是正文命令，不是公式。

调用方只决定「用哪些 kind」和「改成什么形态」：``count_blanks`` 用全部形态，
``clean_answer_slot`` 用 ``SLOT_KINDS``，contract/exam_source 清洗用
``CONTEXT_KINDS``（不把无类型的 ``（ ）`` 猜成填空）。识别器本身不猜题型。
"""

from __future__ import annotations

import bisect
import re
from dataclasses import dataclass

from app.core.content import latex_style_dict

__all__ = [
    "FILLIN",
    "PAREN",
    "PAREN_TOKEN",
    "Blank",
    "TrailingSlot",
    "ALL_KINDS",
    "CONTEXT_KINDS",
    "SLOT_KINDS",
    "CHOICE_KINDS",
    "KIND_SLOT_PAREN",
    "KIND_SLOT_TOKEN",
    "find_blanks",
    "count_blanks",
    "collapse_trailing_slots",
    "replace_trailing_slot",
    "strip_trailing_hand_slots",
    "trailing_filled_paren",
    "remove",
    "rewrite",
]

FILLIN = "\\fillin"
# 选择题的作答位命令；末尾收敛时它与手绘空括号是同一个作答位的两种写法。
PAREN = "\\paren"
PAREN_TOKEN = r"\\paren\*?(?:\[[^\]]*\])?"

# 识别出的空位种类。
KIND_FILLIN = "fillin"
KIND_BLANK = "blank"
KIND_UNDERLINE = "underline"
KIND_LEFTRIGHT = "leftright"
KIND_PAREN = "paren"
KIND_FULLWIDTH = "fullwidth"
KIND_UNDERSCORE = "underscore"
KIND_ESCAPED = "escaped"
KIND_BARE = "bare"

ALL_KINDS = frozenset({
    KIND_FILLIN, KIND_BLANK, KIND_UNDERLINE, KIND_LEFTRIGHT, KIND_PAREN,
    KIND_FULLWIDTH, KIND_UNDERSCORE, KIND_ESCAPED, KIND_BARE,
})
# 作答位清洗：全部形态都落成 \fillin。
SLOT_KINDS = ALL_KINDS
# 选择题：只删空括号，不碰 \fillin 之类的显式占位。
CHOICE_KINDS = frozenset({KIND_LEFTRIGHT, KIND_PAREN})
# 无题型上下文的 contract / exam_source 清洗：不替老师猜「（ ）」是填空还是选择。
CONTEXT_KINDS = ALL_KINDS - CHOICE_KINDS


@dataclass(frozen=True)
class Blank:
    """一个识别出的空位：``text[start:end]`` 就是原文里的占位片段。"""

    start: int
    end: int
    kind: str
    hint: str = ""
    star: bool = False


_SP = r"[ \t\u3000]"
# underline 里合法的「空白内容」：空格、~、控制间距、\quad/\qquad、\hspace、\phantom、\text{ }。
_BLANK_UNIT = (
    rf"(?:{_SP}+|~|\\[,;:! ]|\\q?quad(?![A-Za-z])"
    rf"|\\hspace\*?{_SP}*\{{[^{{}}]*\}}"
    rf"|\\phantom{_SP}*\{{[^{{}}]*\}}"
    rf"|\\text{_SP}*\{{[ \t\u3000~]*\}})"
)
_UNDERLINE = rf"\\underline{_SP}*\{{{_BLANK_UNIT}*\}}"
# 可选参数前的空格只在参数真的存在时吞掉；``\fillin 处`` 里的空格必须留给正文。
_FILLIN = (
    rf"\\fillin(?![A-Za-z])(?P<fstar>{_SP}*\*)?"
    rf"(?:{_SP}*\[(?P<fhint>[^\]]*)\])?(?:{_SP}*\{{{_SP}*\}})?"
)
_BLANK_CMD = rf"\\blank(?![A-Za-z])(?:\{{{_SP}*\}})?"
_LEFTRIGHT = rf"\\left{_SP}*\({_SP}*\\right{_SP}*\)"
_PAREN = rf"[（(]{_SP}*[）)]"
_SLOT_OPEN = rf"(?:\\left{_SP}*\(|[（(])"
_SLOT_CLOSE = rf"(?:\\right{_SP}*\)|[）)])"
# 末尾作答位：一对括号里只有空白（空白口径与 `_BLANK_UNIT` 同一份），允许 \left / \right。
_TRAILING_SLOT = rf"{_SLOT_OPEN}(?:{_BLANK_UNIT})*{_SLOT_CLOSE}"
# 作答位之间允许夹空白、句读与公式定界符：句号落在括号后仍算末尾作答位。
_TAIL_GAP = r"[$ \t\u3000\xa0。．.；;：:！!？?…，,、]+"
_TAIL_PIECE = re.compile(
    rf"(?P<slot>{_TRAILING_SLOT})|(?P<token>{PAREN_TOKEN})|(?P<gap>{_TAIL_GAP})")
_TRAILING_SLOT_RE = re.compile(_TRAILING_SLOT)
# 末尾「带内容的括号」：`(1,2)` 是题面的一部分，不是作答位，但占住了末尾位置。
_STRIP_TAIL_GAP = re.compile(rf"{_TAIL_GAP}\Z")
_TAIL_FILLED_PAREN = re.compile(
    rf"{_SLOT_OPEN}(?P<inner>[^{{}}（）()]*){_SLOT_CLOSE}\Z")
_BLANK_ONLY = re.compile(rf"(?:{_BLANK_UNIT})*\Z")
# 裸单下划线：后面允许空格，但空格后不能接标识符/花括号/反斜杠。
_BARE = rf"(?<![A-Za-z0-9_\\])_(?![ \t\u3000]*[A-Za-z0-9_\\{{])"

_BLANK_RE = re.compile(
    rf"(?P<escaped>(?:\\_){{2,}})"
    rf"|(?P<fillin>{_FILLIN})"
    rf"|(?P<blankcmd>{_BLANK_CMD})"
    rf"|(?P<underline>{_UNDERLINE})"
    rf"|(?P<leftright>{_LEFTRIGHT})"
    rf"|(?P<paren>{_PAREN})"
    rf"|(?P<fullwidth>＿{{2,}})"
    rf"|(?P<underscore>_{{2,}})"
    rf"|(?P<bare>{_BARE})"
)

# 这些命令的花括号组是文字/环境名/路径，组内不识别空位。
_PROTECTED_RE = re.compile(
    r"\\(?:begin|end|label|ref|eqref|includegraphics|text|textrm|textsf|texttt"
    r"|textnormal|mbox|hbox|operatorname|url|cite|bibitem)"
    r"[ \t]*(?:\[[^\]]*\])?[ \t]*\{[^{}]*\}"
)


def _protected_spans(text: str) -> list[tuple[int, int]]:
    return [(match.start(), match.end()) for match in _PROTECTED_RE.finditer(text)]


def _inside_protected(spans: list[tuple[int, int]], start: int, end: int) -> bool:
    """整段都落在受保护组里才跳过；``\\underline{\\text{ }}`` 这种包含关系不算。"""
    if not spans:
        return False
    index = bisect.bisect_right([item[0] for item in spans], start) - 1
    return index >= 0 and start >= spans[index][0] and end <= spans[index][1]


def _inside_math(spans: list[tuple[int, int, bool]], pos: int) -> bool:
    if not spans:
        return False
    index = bisect.bisect_right([item[0] for item in spans], pos) - 1
    return index >= 0 and pos < spans[index][1]


def _kind_of(match: re.Match[str]) -> str | None:
    for name, kind in (
        ("escaped", KIND_ESCAPED), ("fillin", KIND_FILLIN),
        ("blankcmd", KIND_BLANK), ("underline", KIND_UNDERLINE),
        ("leftright", KIND_LEFTRIGHT), ("paren", KIND_PAREN),
        ("fullwidth", KIND_FULLWIDTH), ("underscore", KIND_UNDERSCORE),
        ("bare", KIND_BARE),
    ):
        if match.group(name) is not None:
            return kind
    return None


def find_blanks(text: object) -> list[Blank]:
    """返回文本里的全部空位，按出现顺序；不产生任何改写。"""
    source = str(text or "")
    if not source:
        return []
    math = latex_style_dict.math_spans(source)
    protected = _protected_spans(source)
    found: list[Blank] = []
    for match in _BLANK_RE.finditer(source):
        kind = _kind_of(match)
        if kind is None:
            continue
        start, end = match.start(), match.end()
        if _inside_protected(protected, start, end):
            continue
        # 裸下划线只在数学段外算空位；其余形态（\fillin、空 underline 等）
        # 在数学段里也确实是占位，改写时再负责拆段。
        if kind == KIND_BARE and _inside_math(math, start):
            continue
        found.append(Blank(
            start=start,
            end=end,
            kind=kind,
            hint=(match.group("fhint") or "").strip(),
            star=bool(match.group("fstar")),
        ))
    return found


def count_blanks(text: object) -> int:
    """数空：与作答位清洗共用同一个识别器。"""
    return len(find_blanks(text))


@dataclass(frozen=True)
class TrailingSlot:
    """末尾收敛后留下的那个作答位：``kind`` 是 ``paren`` 或 ``token``。

    ``count`` 是收敛前的作答位个数（用于统计「双括号」），``start`` 是保留片段的起点。
    """

    kind: str
    start: int
    count: int = 1


KIND_SLOT_PAREN = "paren"
KIND_SLOT_TOKEN = "token"


def collapse_trailing_slots(text: object) -> tuple[str, TrailingSlot | None]:
    r"""末尾连续作答位只留最左边一个，返回 ``(新文本, 保留的那个)``。

    ``(\qquad)\paren``、``(\qquad)(\qquad)`` 是同一个作答位被写了两次，渲染出来
    就是「( ) ( )」。括号里只要有内容（``(1,2)``）就不是作答位，原样不动。句读与
    公式定界符允许夹在末尾作答位之间（``$m=(\qquad)$。``），否则判不出末尾。
    """
    source = str(text or "")
    if not source:
        return source, None
    pieces = list(_TAIL_PIECE.finditer(source))
    cursor = len(source)
    tail: list[re.Match[str]] = []
    for match in reversed(pieces):
        if match.end() != cursor:
            break
        tail.insert(0, match)
        cursor = match.start()
    slots = [match for match in tail
             if match.group("slot") is not None or match.group("token") is not None]
    if not slots:
        return source, None
    keep = slots[0]
    kind = KIND_SLOT_PAREN if keep.group("slot") is not None else KIND_SLOT_TOKEN
    if len(slots) == 1:
        return source, TrailingSlot(kind, keep.start())
    dropped = {id(match) for match in slots[1:]}
    out: list[str] = []
    copied = 0
    for match in tail:
        if id(match) in dropped:
            out.append(source[copied:match.start()])
            copied = match.end()
    out.append(source[copied:])
    return "".join(out), TrailingSlot(kind, keep.start(), len(slots))


def replace_trailing_slot(text: object, slot: TrailingSlot | None,
                          replacement: str = PAREN) -> str:
    """把 ``collapse_trailing_slots`` 保留下来的那个作答位替换成 ``replacement``。

    选择题收口用：结果统一落成 ``\\paren``，但只替换括号本体，后面的
    公式定界符 ``$`` 与句读留在原位。``slot`` 为空或位置对不上时原样返回。
    """
    source = str(text or "")
    if slot is None:
        return source
    match = _TRAILING_SLOT_RE.match(source, slot.start)
    if match is None:
        return source
    return source[:slot.start] + replacement + source[match.end():]


def trailing_filled_paren(text: object) -> int:
    r"""末尾「括号里有内容」的括号起点（允许最后跟空白/句读/公式定界符）；没有返回 ``-1``。

    ``(1,2)``、``\left(x\right)`` 是题面的一部分，不是作答位；但末尾位置已经被这对
    括号占住，选择题不该再往后堆一个 ``\paren``。``$f(x)$`` 里的 ``f(x)`` 是函数记号、
    不是独立括号：起点前一个字符是标识符时不算。
    """
    core = _STRIP_TAIL_GAP.sub("", str(text or ""))
    match = _TAIL_FILLED_PAREN.search(core)
    if match is None:
        return -1
    if _BLANK_ONLY.match(match.group("inner")):
        return -1
    if match.start() > 0:
        before = core[match.start() - 1]
        if before.isascii() and (before.isalnum() or before == "_"):
            return -1
    return match.start()


def strip_trailing_hand_slots(text: object) -> str:
    r"""删掉末尾连续的手绘空括号（``(\quad)`` 一族），保留其后的句读与公式定界符。

    只认与 :func:`collapse_trailing_slots` 同款的空白口径；括号里有内容
    （``(1,2)``）不是作答位，原样保留。给「末尾带图块」的选择题收口用：作答位
    统一落成 ``\paren`` 之前，先把原卷手绘空括号摘掉，避免渲染成两对括号。
    """
    source = str(text or "")
    if not source:
        return source
    # 同一段手绘空括号后面只允许跟空白/句读/公式定界符，避免误删题面里的括号。
    trailing = re.compile(_TRAILING_SLOT + rf"(?=(?:{_TAIL_GAP})*\Z)")
    out = source
    while True:
        match = trailing.search(out)
        if match is None:
            return out
        out = out[:match.start()] + out[match.end():]


def _warnings(blanks: list[Blank]) -> list[str]:
    warnings: list[str] = []
    for blank in blanks:
        if blank.kind != KIND_FILLIN:
            continue
        if blank.star:
            warnings.append(r"\fillin* 已归一为 \fillin（星号参数不支持）")
        if blank.hint:
            warnings.append(
                r"\fillin 的可选参数「%s」已移除，按普通填空处理" % blank.hint)
    return list(dict.fromkeys(warnings))


def _math_piece(source: str, start: int, end: int, unclosed: bool) -> tuple[str, int, int]:
    delim = "$$" if source.startswith("$$", start) else "$"
    inner_start = start + len(delim)
    inner_end = end if unclosed else end - len(delim)
    return delim, inner_start, inner_end


def _rewrite_math(source: str, start: int, end: int, unclosed: bool,
                  blanks: list[Blank]) -> str:
    delim, inner_start, inner_end = _math_piece(source, start, end, unclosed)
    if len(blanks) == 1:
        blank = blanks[0]
        if (not source[inner_start:blank.start].strip()
                and not source[blank.end:inner_end].strip()):
            return FILLIN
    pieces: list[str] = []
    cursor = inner_start
    for blank in blanks:
        pieces.append(source[cursor:blank.start])
        pieces.append(FILLIN)
        cursor = blank.end
    pieces.append(source[cursor:inner_end])
    out: list[str] = []
    for index, piece in enumerate(pieces):
        if index % 2:
            out.append(FILLIN)
            continue
        core = piece.strip()
        if core:
            out.append(delim + core + delim)
    return "".join(out)


def rewrite(text: object, kinds: frozenset[str] | set[str] | None = None
            ) -> tuple[str, list[str]]:
    """把选中的空位统一改写成裸 ``\\fillin``，返回 ``(新文本, 警告)``。

    数学段内的空位会拆开 ``$...$``：整段只有一个空位时直接剥掉定界符，
    嵌在中间时按空位切成 ``$前缀$\\fillin$后缀$``，绝不产出 ``$\\fillin$``。
    """
    source = str(text or "")
    blanks = [blank for blank in find_blanks(source)
              if kinds is None or blank.kind in kinds]
    if not blanks:
        return source, []
    warnings = _warnings(blanks)
    spans = latex_style_dict.math_spans(source)
    out: list[str] = []
    cursor = 0
    index = 0
    for start, end, unclosed in spans:
        _, inner_start, inner_end = _math_piece(source, start, end, unclosed)
        while index < len(blanks) and blanks[index].end <= inner_start:
            blank = blanks[index]
            out.append(source[cursor:blank.start])
            out.append(FILLIN)
            cursor = blank.end
            index += 1
        inside: list[Blank] = []
        while index < len(blanks) and blanks[index].start < end:
            blank = blanks[index]
            if blank.start >= inner_start and blank.end <= inner_end:
                inside.append(blank)
            index += 1
        out.append(source[cursor:start])
        out.append(_rewrite_math(source, start, end, unclosed, inside) if inside
                   else source[start:end])
        cursor = end
    while index < len(blanks):
        blank = blanks[index]
        out.append(source[cursor:blank.start])
        out.append(FILLIN)
        cursor = blank.end
        index += 1
    out.append(source[cursor:])
    return "".join(out), list(dict.fromkeys(warnings))


def remove(text: object, kinds: frozenset[str] | set[str]) -> str:
    """删掉选中的空位片段（选择题的空括号用），其余字符逐字保留。"""
    source = str(text or "")
    blanks = [blank for blank in find_blanks(source) if blank.kind in kinds]
    if not blanks:
        return source
    out: list[str] = []
    cursor = 0
    for blank in blanks:
        out.append(source[cursor:blank.start])
        cursor = blank.end
    out.append(source[cursor:])
    return "".join(out)
