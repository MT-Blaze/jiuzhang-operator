r"""分段函数与数集的结构归一（纯函数，无 IO、无网络、无数据库）。

三条口径（2026-12-07 用户拍板）：

1. 分段函数统一 \begin{cases}...\end{cases}。AI 产出的
   \left\{\begin{aligned}...\end{aligned}\right. 家族（含 array / matrix 包装）
   在能无损拆出「取值, 条件」时收敛成 cases；拆不出来（嵌套环境、括号不闭合、
   一行多个 &、逗号两侧为空）就原样保留，不猜。
2. 数集统一粗体 \mathbf{R}（R/N/Z/Q/C），把 \mathbb{X} 收敛过去。只认这五个
   大写字母，且要求后面不是字母或数字：\mathbf{v}、\mathbf{A} 等向量/矩阵写法、
   \mathbb{P} 等其它字母一律不动。
3. 补集 ∁（U+2201）统一 \complement：原卷 OCR 把 ∁ 认成带重音的
   \check{\partial} / \breve{\partial} / \tilde{\partial}，甚至只剩
   \partial_{U}。\partial 本体是偏导，绝不全局替换（判定口径见下方补集段）。

只在数学段内动手，与写法字典同一口径；幂等。本模块只做结构判断，不读写库、
不打印、不联网；分段函数的定界扫描与写法字典共用 math_spans / _protected_spans。

为什么不写进 latex_norm 种子：它的别名驱动只认「单命令码」（_command_name 对
多 token 码返回空），把 mathbb 登记成 mathbf 会变成全局命令替换，连 mathbb{P}
一起改坏；cases 这种结构码同样不在命令级改写范围内。所以口径落在这里，
由 normalize_latex、latex_norm.clean、latex_compare.normalize_for_compare 调用；
冻结的 latex_style_dict 一行不动。
"""

from __future__ import annotations

import re
from typing import Any

__all__ = [
    "normalize", "normalize_with_rules", "normalize_span", "normalize_complement",
    "NUMBER_SET_LETTERS",
]

# 数集只认这五个字母：R 实数、N 自然数、Z 整数、Q 有理数、C 复数。
NUMBER_SET_LETTERS = "RNZQC"

# \mathbb{R} → \mathbf{R}。后面不许紧跟字母/数字，避免把 \mathbb{RR}、
# 或 \mathbb{R}x 这类并置写法误当成数集（数集后面跟运算符、上下标、括号、
# 标点、空白都合法）。
_NUMBER_SET_BRACED = re.compile(r"\\mathbb\s*\{\s*([RNZQC])\s*\}(?![A-Za-z0-9])")
# 无花括号的 \mathbb R 同样收敛；仍要求后面不是字母/数字。
_NUMBER_SET_BARE = re.compile(r"\\mathbb\s+([RNZQC])(?![A-Za-z0-9])")

# \left\{ 后接 aligned / matrix / array 三种包装；array 的列格式单独吃掉。
_CASES_OPEN = re.compile(
    r"\\left\s*(?:\\\{|\\lbrace)\s*\\begin\{(?P<env>aligned|matrix|array)\}"
)

# \right. 或真实题库里常见的 \right$（\right 后直接收数学段）；\right\} 不收——
# cases 自带右花括号，再保留一个会多一层。
_CASES_RIGHT = re.compile(r"\\right\s*(?:\.|(?=\$)|$)")


def _read_command(text: str, start: int) -> tuple[str | None, int]:
    r"""\alpha → ("alpha", 尾后)；控制符号返回 (None, 尾后)。"""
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


def _skip_ws(text: str, index: int) -> int:
    while index < len(text) and text[index].isspace():
        index += 1
    return index


def _brace_end(text: str, start: int) -> int | None:
    r"""text[start] == "{" 时返回配对右括号之后的位置；没闭合返回 None。"""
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


def _find_body_end(text: str, start: int, env: str) -> tuple[int, int] | None:
    r"""找 \end{env} 的起点与终点；body 里出现嵌套环境或括号失衡就放弃。"""
    depth = 0
    index = start
    n = len(text)
    while index < n:
        if text[index] == "\\":
            if text.startswith("\\\\", index):
                index += 2
                continue
            name, tail = _read_command(text, index)
            if name in ("begin", "end"):
                if depth == 0 and name == "end" and text.startswith("\\end{%s}" % env, index):
                    return index, index + len("\\end{%s}" % env)
                # 嵌套环境（无论哪种）都不猜：交给人工，原样保留。
                return None
            index = tail
            continue
        char = text[index]
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth < 0:
                return None
        index += 1
    return None


def _split_comma(row: str) -> tuple[str, str] | None:
    r"""在第一个不在括号里的逗号处切开；\, 这类控制符号不算。

    圆括号、方括号、花括号都算「括号内」：坐标 (1,2)、区间 [0,1] 里的逗号
    不能当成「取值, 条件」的分隔符，否则会把 (1,2) 拆成 (1, & 2)。
    """
    stack: list[str] = []
    closing = {")": "(", "]": "[", "}": "{"}
    index = 0
    while index < len(row):
        char = row[index]
        if char == "\\":
            index += 2
            continue
        if char in "([{":
            stack.append(char)
        elif char in ")]}":
            if stack and stack[-1] == closing[char]:
                stack.pop()
        elif char == "," and not stack:
            return row[:index], row[index + 1:]
        index += 1
    return None


def _convert_rows(body: str) -> str | None:
    r"""aligned/array/matrix 的 body → cases 的 body；拆不干净返回 None。"""
    if "\\begin{" in body or "\\end{" in body:
        return None
    rows: list[str] = []
    seps: list[str] = []
    buffer: list[str] = []
    depth = 0
    ampersands = 0
    index = 0
    n = len(body)
    while index < n:
        char = body[index]
        if char == "\\":
            if body.startswith("\\\\", index):
                if depth == 0:
                    end = index + 2
                    sep = "\\\\"
                    if end < n and body[end] == "[":
                        close = body.find("]", end)
                        if close < 0:
                            return None
                        sep = body[index:close + 1]
                        end = close + 1
                    rows.append("".join(buffer))
                    seps.append(sep)
                    buffer = []
                    ampersands = 0
                    index = end
                    continue
                buffer.append("\\\\")
                index += 2
                continue
            buffer.append(body[index:index + 2])
            index += 2
            continue
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth < 0:
                return None
        elif char == "&" and depth == 0:
            # 对齐符只用来分列：拼回一行后按「取值, 条件」重新切。
            ampersands += 1
            if ampersands > 1:
                return None
            index += 1
            continue
        buffer.append(char)
        index += 1
    if depth != 0:
        return None
    rows.append("".join(buffer))
    while rows and not rows[-1].strip():
        rows.pop()
        if seps:
            seps.pop()
    if not rows:
        return None
    converted: list[str] = []
    for row in rows:
        row = re.sub(r"[ \t]{2,}", " ", row).strip()
        if not row:
            return None
        split = _split_comma(row)
        if split is None:
            text = row
        else:
            left, right = split
            left, right = left.rstrip(), right.strip()
            if not left or not right:
                return None
            text = left + ", & " + right
        if "\\begin{" in text or "\\end{" in text:
            return None
        converted.append(text)
    pieces = [converted[0]]
    for sep, text in zip(seps, converted[1:]):
        pieces.append(" " + sep + " " + text)
    return "".join(pieces)


def _text_spans(segment: str) -> list[tuple[int, int]]:
    r"""\text{} / \textbf{} 等文字组的区间；\begin / \end 的环境名本身不算。"""
    from app.core.content import latex_style_dict as style

    return [(start, end) for start, end in style._protected_spans(segment)
            if not segment.startswith(("\\begin", "\\end"), start)]


def _cases(segment: str) -> tuple[str, bool]:
    r"""数学段内把可无损拆分的 \left\{\begin{aligned} 家族换成 cases。"""
    if "\\begin{" not in segment:
        return segment, False
    protected = _text_spans(segment)
    changed = False
    search_from = 0
    while True:
        match = _CASES_OPEN.search(segment, search_from)
        if match is None:
            return segment, changed
        if _overlaps(match.start(), match.end(), protected):
            search_from = match.end()
            continue
        env = match.group("env")
        body_start = match.end()
        if env == "array":
            body_start = _skip_ws(segment, body_start)
            if body_start >= len(segment) or segment[body_start] != "{":
                search_from = match.end()
                continue
            spec_end = _brace_end(segment, body_start)
            if spec_end is None:
                return segment, changed
            body_start = _skip_ws(segment, spec_end)
        end = _find_body_end(segment, body_start, env)
        if end is None:
            search_from = match.end()
            continue
        body_end, env_end = end
        right_start = _skip_ws(segment, env_end)
        right = _CASES_RIGHT.match(segment, right_start)
        if right is None:
            search_from = match.end()
            continue
        body = _convert_rows(segment[body_start:body_end])
        if body is None:
            search_from = match.end()
            continue
        replacement = "\\begin{cases}" + body + "\\end{cases}"
        segment = segment[:match.start()] + replacement + segment[right.end():]
        changed = True
        search_from = match.start() + len(replacement)
    return segment, changed


def _protected_spans(segment: str) -> list[tuple[int, int]]:
    r"""文字/环境名组（\text{} 等）的区间——组内不许改一个字。"""
    from app.core.content import latex_style_dict as style

    return style._protected_spans(segment)


def _overlaps(start: int, end: int, spans: list[tuple[int, int]]) -> bool:
    return any(start < span_end and end > span_start for span_start, span_end in spans)


def _number_sets(segment: str) -> tuple[str, bool]:
    r"""把数学段内的 \mathbb{R/N/Z/Q/C} 收敛成 \mathbf{...}。"""
    if "\\mathbb" not in segment:
        return segment, False
    spans = _protected_spans(segment)
    changed = False

    def replace(match: re.Match[str]) -> str:
        nonlocal changed
        if _overlaps(match.start(), match.end(), spans):
            return match.group(0)
        changed = True
        return "\\mathbf{" + match.group(1) + "}"

    segment = _NUMBER_SET_BRACED.sub(replace, segment)
    segment = _NUMBER_SET_BARE.sub(replace, segment)
    return segment, changed


# ---------------------------------------------------------------- 补集 ∁（2026-12-07）
#
# 原卷 OCR/识别把补集 ∁（U+2201，教材写法 \complement）认成带重音的
# \partial：\check{\partial}、\breve{\partial}、\tilde{\partial}，或者重音丢了
# 只剩 \partial_{U}。\partial 本身是偏导（\dfrac{\partial f}{\partial x}），
# 绝不全局替换，判定分两档：
#
#   ① 带 check / breve / tilde 装饰的 \partial：偏导数不会加这种装饰，直接判补集，
#      连装饰一起换成 \complement，下标原样搬到 \complement 上；
#   ② 裸 \partial：必须同时满足「下标是单个大写字母（可套 \mathbf/\mathrm/\mathbb）」
#      「这一带（段内或前后 40 字）有集合运算上下文」「紧跟一个集合操作数」
#      三条才改，拿不准的不动。
#
# 只替换数学段内、文字组（\text{} 等）之外的符号；输出 \complement_{X}，幂等。

_PARTIAL = re.compile(r"\\partial(?![A-Za-z])")
# 装饰命令名；\check{\partial} 与 \check\partial 两种连写都认。
_ACCENT_HEAD = re.compile(r"\\(check|breve|tilde)\s*$")
# 集合运算上下文：并/交/包含/差/空集/补集/属于，或集合花括号。
_SET_CONTEXT = re.compile(
    r"\\cup|\\cap|\\subseteq|\\subsetneqq|\\subset(?![A-Za-z])"
    r"|\\supseteq|\\supset(?![A-Za-z])|\\setminus|\\varnothing|\\emptyset"
    r"|\\complement|\\in(?![A-Za-z])|\\notin|\\left\s*\\\{|\\\{",
)
# 裸 \partial 的下标：只认单个大写字母，可套一层 \mathbf/\mathrm/\mathbb。
_SUBSCRIPT_LETTER = re.compile(
    r"\s*(?:[A-Z]|\\math(?:bf|rm|bb)\s*\{\s*[A-Z]\s*\})\s*\Z",
)
# 下标之后要接一个集合操作数：大写集合名、集合花括号，或别的补集记号。
_SET_OPERAND = re.compile(
    r"\s*(?:[A-Z]|\\math(?:bf|rm|bb)\s*\{\s*[A-Z]\s*\}"
    r"|\\left\s*\\\{|\\\{|\\complement)",
)


def _escaped(text: str, index: int) -> bool:
    r"""text[index] 前面有奇数个反斜杠（即这个字符被转义）时返回 True。"""
    count = 0
    cursor = index - 1
    while cursor >= 0 and text[cursor] == "\\":
        count += 1
        cursor -= 1
    return count % 2 == 1


def _read_subscript(text: str, index: int) -> tuple[str, int] | None:
    r"""读 \partial 之后的 _{...} / _X；没有下标返回 None。"""
    cursor = _skip_ws(text, index)
    if cursor >= len(text) or text[cursor] != "_":
        return None
    cursor = _skip_ws(text, cursor + 1)
    if cursor < len(text) and text[cursor] == "{":
        end = _brace_end(text, cursor)
        if end is None:
            return None
        return text[cursor + 1:end - 1], end
    if cursor < len(text):
        return text[cursor], cursor + 1
    return None


def _decorated_partial(text: str, partial_start: int) -> tuple[int, int] | None:
    r"""\partial 被 \check{...} / \breve{...} / \tilde{...} 包住时返回
    (装饰起点, 装饰终点)；裸重音前缀（\check\partial）同样认。"""
    index = partial_start
    braced = False
    if index > 0 and text[index - 1] == "{" and not _escaped(text, index - 1):
        index -= 1
        braced = True
    head = _ACCENT_HEAD.search(text[:index])
    if head is None:
        return None
    if not braced:
        return head.start(), partial_start + len("\\partial")
    close = _skip_ws(text, partial_start + len("\\partial"))
    if close >= len(text) or text[close] != "}":
        # \check{\partial x} 这类组里还有别的记号：不是单纯补集，原样不动。
        return None
    return head.start(), close + 1


def _complement(segment: str, context: bool = False) -> tuple[str, bool]:
    r"""数学段内的补集误识 → \complement；偏导 \partial 不动。

    context 是「这一带是不是集合运算语境」的预判（调用方按前后文算好）；
    裸 \partial 只在段内或附近有集合运算记号时才动，拿不准的原样保留。
    """
    if "\\partial" not in segment:
        return segment, False
    protected = _protected_spans(segment)
    context = context or _SET_CONTEXT.search(segment) is not None
    edits: list[tuple[int, int, str]] = []
    for match in _PARTIAL.finditer(segment):
        if _overlaps(match.start(), match.end(), protected):
            continue
        decoration = _decorated_partial(segment, match.start())
        if decoration is not None:
            start, head_end = decoration
            if _overlaps(start, head_end, protected):
                continue
            subscript = _read_subscript(segment, head_end)
            if subscript is None:
                edits.append((start, head_end, "\\complement"))
            else:
                content, end = subscript
                edits.append((start, end, "\\complement_{" + content.strip() + "}"))
            continue
        # 裸 \partial：三条同时满足才改，拿不准的原样保留。
        if not context:
            continue
        subscript = _read_subscript(segment, match.end())
        if subscript is None:
            continue
        content, sub_end = subscript
        if not _SUBSCRIPT_LETTER.match(content):
            continue
        if not _SET_OPERAND.match(segment, sub_end):
            continue
        edits.append((match.start(), sub_end, "\\complement_{" + content.strip() + "}"))
    if not edits:
        return segment, False
    pieces: list[str] = []
    cursor = 0
    for start, end, replacement in edits:
        if start < cursor:
            continue
        pieces.append(segment[cursor:start])
        pieces.append(replacement)
        cursor = end
    pieces.append(segment[cursor:])
    return "".join(pieces), True


def normalize_span(segment: str, context: bool = False) -> tuple[str, list[str]]:
    r"""处理一个已切好的数学段（含 $ 定界符）；返回 (新段, 命中规则名)。

    context 是调用方按整段文本算出的「集合运算语境」，只在收裸 \partial 时用。
    """
    rules: list[str] = []
    segment, cases_hit = _cases(segment)
    if cases_hit:
        rules.append("cases")
    segment, set_hit = _number_sets(segment)
    if set_hit:
        rules.append("number_set")
    segment, complement_hit = _complement(segment, context)
    if complement_hit:
        rules.append("complement")
    return segment, rules


def _set_context_near(text: str, start: int, end: int, radius: int = 40) -> bool:
    r"""数学段前后一小段里有没有集合运算记号（跨 $ 段的分隔也认，如
    「$M \cup$ ( $\partial_{U} N$ )」）。"""
    window = text[max(0, start - radius):start] + text[end:min(len(text), end + radius)]
    return _SET_CONTEXT.search(window) is not None


def normalize_with_rules(text: str) -> tuple[str, list[str]]:
    """同 normalize，另交命中规则名（cases / number_set / complement），供清洗口回话术。"""
    if not isinstance(text, str):
        return "", []
    from app.core.content import latex_style_dict as style

    rules: list[str] = []
    pieces: list[str] = []
    cursor = 0
    for start, end, _unclosed in style.math_spans(text):
        pieces.append(text[cursor:start])
        segment, hits = normalize_span(
            text[start:end], _set_context_near(text, start, end))
        pieces.append(segment)
        for name in hits:
            if name not in rules:
                rules.append(name)
        cursor = end
    pieces.append(text[cursor:])
    return "".join(pieces), rules


def normalize_complement(text: Any) -> str:
    """只跑补集 ∁ 收敛（不碰 cases / 数集），供待审池重洗时用。

    生产链路走 normalize（补集是其中一条规则）；重洗历史数据时只想改补集，
    不该顺带把分段函数、数集一起重排，所以单露这一条。幂等。
    """
    if not isinstance(text, str):
        return ""
    from app.core.content import latex_style_dict as style

    pieces: list[str] = []
    cursor = 0
    for start, end, _unclosed in style.math_spans(text):
        pieces.append(text[cursor:start])
        segment, _hit = _complement(
            text[start:end], _set_context_near(text, start, end))
        pieces.append(segment)
        cursor = end
    pieces.append(text[cursor:])
    return "".join(pieces)


def normalize(text: str) -> str:
    """只在数学段内跑结构归一；段外正文原样返回。非字符串返回空串。"""
    return normalize_with_rules(text)[0]
