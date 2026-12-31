from __future__ import annotations
import re
from typing import Any
__all__ = [
    "SYMBOL_ALIASES",
    "SYMBOL_GLYPHS",
    "MINUS_VARIANTS",
    "MAX_UNKNOWN",
    "math_spans",
    "contains_alias",
    "rewrite_alias_spans",
    "clean_for_write",
    "normalize_for_compare",
    "read_command",
    "match_group", ]
SYMBOL_ALIASES: dict[str, str] = {
    "frac": "dfrac",
    "tfrac": "dfrac",
    "le": "leqslant",
    "leq": "leqslant",
    "ge": "geqslant",
    "geq": "geqslant",
    "neq": "ne",
    "emptyset": "varnothing", }
SYMBOL_GLYPHS: dict[str, str] = {
    ">=": "geqslant",
    "<=": "leqslant",
    ">": "gt",
    "<": "lt",
    "≥": "geqslant",
    "⩾": "geqslant",
    "≧": "geqslant",
    "≤": "leqslant",
    "⩽": "leqslant",
    "≦": "leqslant",
    "≠": "ne", }
MINUS_VARIANTS = frozenset("\u2212\uff0d\u2010")
_GROUP_ARG_COMMANDS = {"dfrac": 2, "frac": 2}
_PROTECTED_GROUP_COMMANDS = frozenset({
    "text", "textrm", "textsf", "texttt", "textmd", "mbox", "hbox", "operatorname",
    "textbf", "textit", "emph", "begin", "end", "includegraphics", "label", "ref", })
_COMPARE_TRANSPARENT_COMMANDS = frozenset({
    "left", "right", "quad", "qquad", "thinspace", "negthinspace", "displaystyle", })
_COMPARE_TRANSPARENT_CONTROLS = frozenset({",", ";", ":", "!", " "})
MAX_UNKNOWN = 50
_KNOWN_COMMANDS = frozenset({
    "sin", "cos", "tan", "cot", "sec", "csc", "arcsin", "arccos", "arctan",
    "sinh", "cosh", "tanh", "log", "ln", "lg", "exp", "arg", "deg",
    "lim", "limsup", "liminf", "max", "min", "sup", "inf", "det", "dim", "gcd",
    "lcm", "Pr", "ker", "mod", "bmod", "pmod", "sum", "prod", "int", "iint",
    "iiint", "oint",
    "alpha", "beta", "gamma", "delta", "epsilon", "varepsilon", "zeta", "eta",
    "theta", "vartheta", "iota", "kappa", "lambda", "mu", "nu", "xi", "omicron",
    "pi", "varrho", "sigma", "varsigma", "tau", "upsilon", "phi", "varphi",
    "chi", "psi", "omega", "Gamma", "Delta", "Theta", "Lambda", "Xi", "Pi",
    "Sigma", "Upsilon", "Phi", "Psi", "Omega",
    "pm", "mp", "cdot", "cdots", "dots", "times", "div", "ast", "star", "circ", "bullet",
    "oplus", "ominus", "otimes", "odot", "oslash", "surd", "infty", "partial",
    "nabla", "equiv", "sim", "simeq", "approx", "cong", "ne", "le", "lt", "ge",
    "gt", "ll", "gg", "prec", "succ", "subset", "subseteq", "subsetneq", "triangle",
    "angle", "perp", "parallel", "mid", "supset", "supseteq", "supsetneq", "in", "notin", "ni", "cup", "cap", "not",
    "setminus", "emptyset", "varnothing", "forall", "exists", "nexists", "neg",
    "land", "lor", "wedge", "vee", "to", "gets", "rightarrow", "leftarrow",
    "Rightarrow", "Leftarrow", "leftrightarrow", "Leftrightarrow", "mapsto",
    "implies", "iff", "Longleftrightarrow", "Longrightarrow", "uparrow", "downarrow",
    "frac", "cfrac", "binom", "dbinom", "sqrt", "root", "atop", "over", "choose",
    "stackrel", "overset", "underset", "hat", "check", "acute", "grave",
    "dot", "ddot", "tilde", "widehat", "widetilde", "bar", "overline",
    "underline", "overrightarrow", "overleftarrow", "complement", "bigcap", "bigcup", "hspace", "phantom", "vphantom", "hphantom", "vec", "mathbb", "mathbf", "mathit", "mathrm", "mathsf",
    "mathtt", "mathcal", "boldsymbol", "left", "right", "lfloor", "rfloor", "bigl", "bigr",
    "Bigl", "Bigr", "bigm", "Bigm", "big", "Big", "bigg", "Bigg", "middle",
    "braket", "abs", "norm",
    "matrix", "pmatrix", "bmatrix", "vmatrix", "Vmatrix", "smallmatrix",
    "cases", "dcases", "array", "tabular", "aligned", "align", "alignat",
    "gather", "equation", "split", "displaystyle", "quad", "qquad",
    "thinspace", "negthinspace", "item", "nonumber", "notag", "tag", "fillin", "paren", "blank",
    "centering", "nonegthinspace",
}) | frozenset(SYMBOL_ALIASES) | frozenset(SYMBOL_ALIASES.values()) | \
    _PROTECTED_GROUP_COMMANDS | frozenset(_GROUP_ARG_COMMANDS) | \
    _COMPARE_TRANSPARENT_COMMANDS
_ALIAS_PATTERN = re.compile(
    r"\\(" + "|".join(sorted(SYMBOL_ALIASES, key=len, reverse=True)) + r")(?![A-Za-z])" )
_SCRIPT_VAR = re.compile(r"([A-Za-z])_\{([^{}]*)\}")
def math_spans(text: str) -> list[tuple[int, int, bool]]:
    spans: list[tuple[int, int, bool]] = []
    i = 0
    n = len(text)
    while i < n:
        if text[i] == "\\" and i + 1 < n:
            i += 2
            continue
        if text.startswith("$$", i):
            end = text.find("$$", i + 2)
            if end < 0:
                spans.append((i, n, True))
                break
            spans.append((i, end + 2, False))
            i = end + 2
            continue
        if text[i] == "$":
            end = i + 1
            while end < n:
                if text[end] == "\\":
                    end += 2
                    continue
                if text[end] == "$":
                    break
                end += 1
            if end >= n:
                spans.append((i, n, True))
                break
            spans.append((i, end + 1, False))
            i = end + 1
            continue
        i += 1
    return spans
def contains_alias(text: str) -> bool:
    if not isinstance(text, str):
        return False
    return bool(_ALIAS_PATTERN.search(text))
def rewrite_alias_spans(text: str, aliases: dict | None = None,
                        symbols: dict | None = None) -> str:
    if not isinstance(text, str):
        return ""
    command_aliases = SYMBOL_ALIASES if aliases is None else aliases
    glyph_aliases = SYMBOL_GLYPHS if symbols is None else symbols
    pieces: list[str] = []
    cursor = 0
    for start, end, _unclosed in math_spans(text):
        pieces.append(text[cursor:start])
        segment, _hits, _unknown = _rewrite_span(
            text[start:end], compare=False, aliases=command_aliases,
            symbols=glyph_aliases, cosmetics=False)
        pieces.append(segment)
        cursor = end
    pieces.append(text[cursor:])
    return "".join(pieces)
def clean_for_write(text: Any, aliases: dict | None = None,
                    symbols: dict | None = None) -> dict[str, Any]:
    return _rewrite(text, compare=False, aliases=aliases, symbols=symbols)
def normalize_for_compare(text: Any, aliases: dict | None = None,
                          symbols: dict | None = None) -> dict[str, Any]:
    return _rewrite(text, compare=True, aliases=aliases, symbols=symbols)
def _rewrite(text: Any, *, compare: bool, aliases: dict | None = None,
             symbols: dict | None = None) -> dict[str, Any]:
    if not isinstance(text, str):
        return {"text": "", "changed": False, "rules": [], "unknown": []}
    pieces: list[str] = []
    rules: list[str] = []
    unknown: list[str] = []
    cursor = 0
    spans = math_spans(text)
    for start, end, _unclosed in spans:
        pieces.append(_collapse_prose_whitespace(text[cursor:start]) if compare
                      else text[cursor:start])
        segment, hits, missing = _rewrite_span(
            text[start:end], compare,
            aliases if aliases is not None else SYMBOL_ALIASES,
            symbols if symbols is not None else SYMBOL_GLYPHS)
        if not compare:
            segment, spaced = _thin_space_scripts(segment)
            if spaced:
                _note(rules, "var_space")
        pieces.append(segment)
        for name in hits:
            _note(rules, name)
        for name in missing:
            _note(unknown, name)
        cursor = end
    pieces.append(_collapse_prose_whitespace(text[cursor:]) if compare else text[cursor:])
    cleaned = "".join(pieces)
    from app.core.content import script_norm
    cleaned, script_changed, script_rules = script_norm.normalize(cleaned)
    if script_changed:
        for name in script_rules:
            _note(rules, name)
    if compare:
        cleaned = cleaned.strip()
    return {
        "text": cleaned,
        "changed": cleaned != text,
        "rules": rules,
        "unknown": unknown[:MAX_UNKNOWN], }
def _note(items: list[str], name: str) -> None:
    if name not in items:
        items.append(name)
def _symbol_at(text: str, index: int, symbols: dict) -> tuple[str, str] | None:
    for token in sorted(symbols, key=len, reverse=True):
        if not text.startswith(token, index):
            continue
        if token in (">", "<"):
            previous = text[index - 1] if index else ""
            following = text[index + 1] if index + 1 < len(text) else ""
            if previous in "-<>=" or following in "=<>":
                continue
        elif token in (">=", "<="):
            previous = text[index - 1] if index else ""
            if previous in "-<>=":
                continue
        return token, symbols[token]
    return None
def _rewrite_span(segment: str, compare: bool, aliases: dict,
                  symbols: dict, cosmetics: bool = True) -> tuple[str, list[str], list[str]]:
    out: list[str] = []
    rules: list[str] = []
    unknown: list[str] = []
    i = 0
    n = len(segment)
    after_command = False
    while i < n:
        char = segment[i]
        if char == "\\":
            name, tail = read_command(segment, i)
            if name is None:
                token = segment[i:tail]
                if compare and token[1:2] in _COMPARE_TRANSPARENT_CONTROLS:
                    _note(rules, "compare_spacing")
                    i = tail
                    continue
                out.append(token)
                after_command = False
                i = tail
                continue
            if name in _PROTECTED_GROUP_COMMANDS:
                end = tail
                if end < n and segment[end] == "{":
                    end = match_group(segment, end)
                out.append(segment[i:end])
                after_command = False
                i = end
                continue
            if compare and name in _COMPARE_TRANSPARENT_COMMANDS:
                _note(rules, "compare_layout")
                i = tail
                continue
            alias = aliases.get(name)
            if alias is not None:
                _note(rules, "symbols")
                parsed = _read_args(segment, tail, _GROUP_ARG_COMMANDS.get(alias, 0)) \
                    if cosmetics and alias in _GROUP_ARG_COMMANDS else None
                if parsed is not None:
                    args, end, added = parsed
                    if added:
                        _note(rules, "frac_args")
                    out.append("\\" + alias + "".join(args))
                    i = end
                else:
                    out.append("\\" + alias)
                    i = tail
                after_command = True
                continue
            arity = _GROUP_ARG_COMMANDS.get(name) if cosmetics else None
            if arity is not None:
                parsed = _read_args(segment, tail, arity)
                if parsed is not None:
                    args, end, added = parsed
                    if added:
                        _note(rules, "frac_args")
                    out.append("\\" + name + "".join(args))
                    after_command = True
                    i = end
                    continue
            if name not in _KNOWN_COMMANDS:
                _note(unknown, name)
            out.append(segment[i:tail])
            after_command = True
            i = tail
            continue
        symbol = _symbol_at(segment, i, symbols)
        if symbol is not None:
            token, target = symbol
            _note(rules, "symbols")
            tail = i + len(token)
            out.append("\\" + target)
            if tail < len(segment) and segment[tail].isascii() and segment[tail].isalpha():
                out.append(" ")
            after_command = True
            i = tail
            continue
        if char in "^_" and cosmetics:
            probe = _skip_spaces(segment, i + 1) if compare else i + 1
            atom = _single_atom(segment, probe)
            if atom is not None:
                _note(rules, "script_braces")
                out.append(char + "{" + atom[0] + "}")
                after_command = False
                i = atom[1]
                continue
            out.append(char)
            after_command = False
            i += 1
            continue
        if char in MINUS_VARIANTS and cosmetics:
            _note(rules, "minus")
            out.append("-")
            after_command = False
            i += 1
            continue
        if compare and (char.isspace() or char == "~"):
            _note(rules, "compare_spacing")
            i += 1
            continue
        if compare and after_command and char.isascii() and char.isalpha():
            if not out or out[-1] != " ":
                out.append(" ")
        out.append(char)
        after_command = False
        i += 1
    return "".join(out), rules, unknown
def read_command(text: str, start: int) -> tuple[str | None, int]:
    index = start + 1
    if index >= len(text):
        return None, index
    char = text[index]
    if char.isascii() and char.isalpha():
        end = index
        while end < len(text) and text[end].isascii() and text[end].isalpha():
            end += 1
        return text[index:end], end
    return None, index + 1
def match_group(text: str, start: int) -> int:
    depth = 0
    i = start
    n = len(text)
    while i < n:
        if text[i] == "\\" and i + 1 < n:
            i += 2
            continue
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    return n
def _protected_spans(text: str) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    i = 0
    n = len(text)
    while i < n:
        if text[i] != "\\":
            i += 1
            continue
        name, tail = read_command(text, i)
        if name in _PROTECTED_GROUP_COMMANDS:
            end = tail
            if end < n and text[end] == "{":
                end = match_group(text, end)
            spans.append((i, end))
            i = end
            continue
        i = tail
    return spans
def _overlaps(start: int, end: int, spans: list[tuple[int, int]]) -> bool:
    return any(start < span_end and end > span_start for span_start, span_end in spans)
def _thin_space_scripts(segment: str) -> tuple[str, bool]:
    spans = _protected_spans(segment)
    tokens = [match for match in _SCRIPT_VAR.finditer(segment)
              if not _overlaps(match.start(), match.end(), spans)]
    if len(tokens) < 2:
        return segment, False
    pieces: list[str] = []
    cursor = 0
    changed = False
    for previous, current in zip(tokens, tokens[1:]):
        gap = segment[previous.end():current.start()]
        if gap.strip() or _overlaps(previous.end(), current.start(), spans):
            continue
        pieces.append(segment[cursor:previous.end()])
        pieces.append("\\,")
        cursor = current.start()
        changed = True
    if not changed:
        return segment, False
    pieces.append(segment[cursor:])
    return "".join(pieces), True
def _collapse_prose_whitespace(segment: str) -> str:
    if not segment:
        return ""
    collapsed = " ".join(segment.split())
    return collapsed
def _skip_spaces(text: str, index: int) -> int:
    i = index
    while i < len(text) and text[i] == " ":
        i += 1
    return i
def _single_atom(text: str, index: int) -> tuple[str, int] | None:
    if index >= len(text):
        return None
    char = text[index]
    if char.isascii() and char.isalnum():
        return char, index + 1
    return None
def _read_args(text: str, start: int, count: int) -> tuple[list[str], int, bool] | None:
    args: list[str] = []
    added = False
    i = start
    for _ in range(count):
        i = _skip_spaces(text, i)
        if i >= len(text):
            return None
        char = text[i]
        if char == "{":
            end = match_group(text, i)
            if end >= len(text) and text[end - 1] != "}":
                return None
            args.append(text[i:end])
            i = end
            continue
        if char == "\\":
            name, end = read_command(text, i)
            if name is None:
                return None
            args.append(text[i:end])
            i = end
            continue
        if char.isascii() and char.isalnum():
            args.append("{" + char + "}")
            added = True
            i += 1
            continue
        return None
    return args, i, added
