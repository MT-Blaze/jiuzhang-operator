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
    "rewrite", ]
FILLIN = "\\fillin"
PAREN = "\\paren"
PAREN_TOKEN = r"\\paren\*?(?:\[[^\]]*\])?"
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
    KIND_FULLWIDTH, KIND_UNDERSCORE, KIND_ESCAPED, KIND_BARE, })
SLOT_KINDS = ALL_KINDS
CHOICE_KINDS = frozenset({KIND_LEFTRIGHT, KIND_PAREN})
CONTEXT_KINDS = ALL_KINDS - CHOICE_KINDS
@dataclass(frozen=True)
class Blank:
    start: int
    end: int
    kind: str
    hint: str = ""
    star: bool = False
_SP = r"[ \t\u3000]"
_BLANK_UNIT = (
    rf"(?:{_SP}+|~|\\[,;:! ]|\\q?quad(?![A-Za-z])"
    rf"|\\hspace\*?{_SP}*\{{[^{{}}]*\}}"
    rf"|\\phantom{_SP}*\{{[^{{}}]*\}}"
    rf"|\\text{_SP}*\{{[ \t\u3000~]*\}})" )
_UNDERLINE = rf"\\underline{_SP}*\{{{_BLANK_UNIT}*\}}"
_FILLIN = (
    rf"\\fillin(?![A-Za-z])(?P<fstar>{_SP}*\*)?"
    rf"(?:{_SP}*\[(?P<fhint>[^\]]*)\])?(?:{_SP}*\{{{_SP}*\}})?" )
_BLANK_CMD = rf"\\blank(?![A-Za-z])(?:\{{{_SP}*\}})?"
_LEFTRIGHT = rf"\\left{_SP}*\({_SP}*\\right{_SP}*\)"
_PAREN = rf"[（(]{_SP}*[）)]"
_SLOT_OPEN = rf"(?:\\left{_SP}*\(|[（(])"
_SLOT_CLOSE = rf"(?:\\right{_SP}*\)|[）)])"
_TRAILING_SLOT = rf"{_SLOT_OPEN}(?:{_BLANK_UNIT})*{_SLOT_CLOSE}"
_TAIL_GAP = r"[$ \t\u3000\xa0。．.；;：:！!？?…，,、]+"
_TAIL_PIECE = re.compile(
    rf"(?P<slot>{_TRAILING_SLOT})|(?P<token>{PAREN_TOKEN})|(?P<gap>{_TAIL_GAP})")
_TRAILING_SLOT_RE = re.compile(_TRAILING_SLOT)
_STRIP_TAIL_GAP = re.compile(rf"{_TAIL_GAP}\Z")
_TAIL_FILLED_PAREN = re.compile(
    rf"{_SLOT_OPEN}(?P<inner>[^{{}}（）()]*){_SLOT_CLOSE}\Z")
_BLANK_ONLY = re.compile(rf"(?:{_BLANK_UNIT})*\Z")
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
    rf"|(?P<bare>{_BARE})" )
_PROTECTED_RE = re.compile(
    r"\\(?:begin|end|label|ref|eqref|includegraphics|text|textrm|textsf|texttt"
    r"|textnormal|mbox|hbox|operatorname|url|cite|bibitem)"
    r"[ \t]*(?:\[[^\]]*\])?[ \t]*\{[^{}]*\}" )
def _protected_spans(text: str) -> list[tuple[int, int]]:
    return [(match.start(), match.end()) for match in _PROTECTED_RE.finditer(text)]
def _inside_protected(spans: list[tuple[int, int]], start: int, end: int) -> bool:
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
        ("bare", KIND_BARE), ):
        if match.group(name) is not None:
            return kind
    return None
def find_blanks(text: object) -> list[Blank]:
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
        if kind == KIND_BARE and _inside_math(math, start):
            continue
        found.append(Blank(
            start=start,
            end=end,
            kind=kind,
            hint=(match.group("fhint") or "").strip(),
            star=bool(match.group("fstar")), ))
    return found
def count_blanks(text: object) -> int:
    return len(find_blanks(text))
@dataclass(frozen=True)
class TrailingSlot:
    kind: str
    start: int
    count: int = 1
KIND_SLOT_PAREN = "paren"
KIND_SLOT_TOKEN = "token"
def collapse_trailing_slots(text: object) -> tuple[str, TrailingSlot | None]:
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
    source = str(text or "")
    if slot is None:
        return source
    match = _TRAILING_SLOT_RE.match(source, slot.start)
    if match is None:
        return source
    return source[:slot.start] + replacement + source[match.end():]
def trailing_filled_paren(text: object) -> int:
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
    source = str(text or "")
    if not source:
        return source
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
