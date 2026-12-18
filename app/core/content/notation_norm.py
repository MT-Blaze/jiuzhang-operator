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
   \partial_{U}；Word 字符设置还会把 ∁ 渲染成 o/O/Q/C，MinerU 照读成
   \check{\mathrm{o}}、\tilde{\mathfrak{Q}}、\tilde{\mathfrak{O}} 这类写法，
   或直接套成 \tilde{\complement}。\partial 本体是偏导，绝不全局替换；
   o/O/Q/C 只在集合语境或紧跟集合操作数时才收（判定口径见下方补集段）。
4. 跨段定界符（2026-12-08）：MinerU 把 \left\{ … \right\} 用 $ 劈成两段，
   两段各自缺一半定界符，MathJax 必报错。同一行相邻两段前缺后补、中间只隔短
   连接词时合并回一段（连接词包成 \text{...}）；合完仍不配对就原样保留，
   由 sanity_check 报体检（判定口径见下方跨段定界符段）。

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
# cases 自带右花括号，再保留一个会多一层。环境收尾与 \right 之间允许夹 OCR 残留标点
# （``\end{array} , \right$`` / ``\end{array} . \right$``）。
_CASES_RIGHT = re.compile(r"[\s,，.。;；]*\\right\s*(?:\.|(?=\$)|$)")

# mathtools 的 dcases / rcases / drcases 与 cases* 在 MathJax 里没有对应环境，
# 统一退回标准 cases（语义都是分段大括号，cases 自带左花括号）。
_CASES_ENV_ALIAS = re.compile(
    r"\\(?P<kind>begin|end)\{(?P<env>(?:d|r|dr)cases\*?|cases\*)\}"
)
# OCR 把对数函数打成裸文字：ln 7 / lnx / log 2 / log_2 / lg5 → 补回反斜杠命令。
# 命令前不能是反斜杠或字母（\\ln、alnx、logm2 这种带底数的留给后续规则）；
# 紧跟一个独立变量字母（lnx）也认，但 logm2 这类「字母+数字」不抢答。
_BARE_LOG = re.compile(
    r"(?<![\\A-Za-z])(?P<name>ln|log|lg)"
    r"(?=(?:[\s\d(\[{_\\])|(?:[A-Za-z](?![A-Za-z0-9])))"
)
# 漏了定界符的 \right：后面直接是数学段收尾 $、空白结尾、换行/对齐符或中文标点。
# \right. 自身（后面紧跟 .）与 \rightarrow 等长命令名不碰；\right\} / \right) 等
# 合法定界符也不碰。
_MISSING_RIGHT_DELIM = re.compile(
    r"\\right(?!\.)(?![A-Za-z])(?=\s*(?:\$|$|\\\\|&|[,，。;；、]))"
)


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


def _row_body(row: str) -> str | None:
    r"""去掉一行里的对齐符 &：最多两列非空；三列以上（a,&b,&c）不猜。"""
    cells: list[str] = []
    buffer: list[str] = []
    depth = 0
    index = 0
    n = len(row)
    while index < n:
        char = row[index]
        if char == "\\":
            buffer.append(row[index:index + 2])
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
            cells.append("".join(buffer))
            buffer = []
            index += 1
            continue
        buffer.append(char)
        index += 1
    if depth != 0:
        return None
    cells.append("".join(buffer))
    if len([cell for cell in cells if cell.strip()]) > 2:
        return None
    return "".join(cells)


def _convert_rows(body: str) -> str | None:
    r"""aligned/array/matrix 的 body → cases 的 body；拆不干净返回 None。"""
    if "\\begin{" in body or "\\end{" in body:
        return None
    rows: list[str] = []
    seps: list[str] = []
    buffer: list[str] = []
    depth = 0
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
        raw = _row_body(row)
        if raw is None:
            return None
        row = re.sub(r"[ \t]{2,}", " ", raw).strip()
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


def _cases_envs(segment: str) -> tuple[str, bool]:
    r"""dcases / rcases / drcases / cases* → 标准 cases（MathJax 只认后者）。"""
    if "cases" not in segment:
        return segment, False
    protected = _text_spans(segment)
    changed = False

    def replace(match: re.Match[str]) -> str:
        nonlocal changed
        if _overlaps(match.start(), match.end(), protected):
            return match.group(0)
        changed = True
        return "\\" + match.group("kind") + "{cases}"

    segment = _CASES_ENV_ALIAS.sub(replace, segment)
    return segment, changed


def _log_functions(segment: str) -> tuple[str, bool]:
    r"""数学段内的裸对数函数名 ln / log / lg 补回反斜杠命令。"""
    if "l" not in segment:
        return segment, False
    protected = _text_spans(segment)
    changed = False

    def replace(match: re.Match[str]) -> str:
        nonlocal changed
        if _overlaps(match.start(), match.end(), protected):
            return match.group(0)
        changed = True
        name = match.group("name")
        tail = match.end()
        # ln7 / lnx：命令名只吃字母，数字或变量字母前补一个空格才不会被粘成 \lnx。
        if tail < len(segment) and segment[tail].isascii() and segment[tail].isalnum():
            return "\\" + name + " "
        return "\\" + name

    segment = _BARE_LOG.sub(replace, segment)
    return segment, changed


def _right_delimiters(segment: str) -> tuple[str, bool]:
    r"""漏了定界符的 \right（常见 \end{aligned}\right$）补成合法空定界 \right.。"""
    if "\\right" not in segment:
        return segment, False
    protected = _text_spans(segment)
    changed = False

    def replace(match: re.Match[str]) -> str:
        nonlocal changed
        if _overlaps(match.start(), match.end(), protected):
            return match.group(0)
        changed = True
        return "\\right."

    segment = _MISSING_RIGHT_DELIM.sub(replace, segment)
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
# 只剩 \partial_{U}。Word 字符设置还会把 ∁ 渲染成 o/O/Q，MinerU 照读成
# \check{\mathrm{o}}_{\mathrm{R}}、\check{Q}_{R} 这类写法。
# \partial 本身是偏导（\dfrac{\partial f}{\partial x}），绝不全局替换，判定分三档：
#
#   ① 带 check / breve / tilde 装饰的 \partial：偏导数不会加这种装饰，直接判补集，
#      连装饰一起换成 \complement，下标原样搬到 \complement 上；
#   ② 带同样装饰的 o/O/Q：可能是 OCR 把 ∁ 当成字母，只在「集合语境」或
#      「紧跟集合操作数」时才收；\check{x}、\check{\mathrm{v}} 等正常用法不碰；
#   ③ 裸 \partial：必须同时满足「下标是单个大写字母（可套 \mathbf/\mathrm/\mathbb）」
#      「这一带（段内或前后 40 字）有集合运算上下文」「紧跟一个集合操作数」
#      三条才改，拿不准的不动。
#
# 只替换数学段内、文字组（\text{} 等）之外的符号；输出 \complement_{X}，幂等。

_PARTIAL = re.compile(r"\\partial(?![A-Za-z])")
# 装饰命令名；\check{\partial} 与 \check\partial 两种连写都认。
# \widetilde 与 \tilde 是同一类波浪饰，OCR 两种都会产出。
_ACCENT_NAMES = r"widetilde|tilde|check|breve"
_ACCENT_HEAD = re.compile(r"\\(" + _ACCENT_NAMES + r")\s*$")
# 补集被渲染成字母/花体：\check{\mathrm{o}}、\check{\mathrm O}、\check{o}、
# \check Q；MinerU 还会把 ∁ 读成花体 \tilde{\mathfrak{Q}} / \tilde{\mathfrak{O}}，
# 以及希腊字母 \tilde{\alpha}_U / \check{\alpha}_U（B-017 第 1 题、B-021 实测）。
# 大写 C 与 \alpha 同属「字面字母」一档，仍受集合语境/操作数门控，不裸改。
_COMPLEMENT_GLYPH = r"(?:[oOQC]|\\alpha(?![A-Za-z]))"
_ACCENT_COMPLEMENT = re.compile(
    r"\\(?P<accent>" + _ACCENT_NAMES + r")\s*"
    r"(?:"
    r"\{\s*(?:\\(?:mathrm|mathbf|mathsf|text|mathfrak)\s*"
    r"(?:\{\s*(?P<wrapped>" + _COMPLEMENT_GLYPH + r")\s*\}"
    r"|(?P<wrapped_bare>" + _COMPLEMENT_GLYPH + r")(?![A-Za-z]))"
    r"|(?P<plain>" + _COMPLEMENT_GLYPH + r"))\s*\}"
    r"|(?P<bare>" + _COMPLEMENT_GLYPH + r")(?![A-Za-z])"
    r")"
)
# 已经写明 \complement 却多套一层波浪/短音装饰：\tilde{\complement}、
# \widetilde\complement。装饰本身是 OCR 噪声（∁ 上方多了一道波浪），直接去掉。
_ACCENT_COMPLEMENT_CMD = re.compile(
    r"\\(?P<accent>" + _ACCENT_NAMES + r")\s*"
    r"(?:\{\s*\\complement\s*\}|\\complement(?![A-Za-z]))"
)
# 集合运算上下文：并/交/包含/差/空集/补集/属于，或集合花括号。
_SET_CONTEXT = re.compile(
    r"\\cup|\\bigcup|\\cap|\\bigcap|\\subseteq|\\subsetneqq"
    r"|\\subset(?![A-Za-z])|\\supseteq|\\supset(?![A-Za-z])"
    r"|\\setminus|\\varnothing|\\emptyset|\\complement"
    r"|\\in(?![A-Za-z])|\\notin|\\left\s*\\\{|\\\{",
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
# o/O/Q 形态的补集后面常直接跟括号：\check{\mathrm{o}}_{\mathrm{R}}(A\cap B)。
_ACCENT_OPERAND = re.compile(
    r"\s*(?:\(|\\left\s*\(|\\\{|\\left\s*\\\{|\\complement"
    r"|[A-Z]|\\math(?:bf|rm|bb)\s*\{\s*[A-Z]\s*\})",
)
# ── 补集 OCR 残渣（B-011 第 9 题）：∁ 被认成疒部汉字塞进 \text{}，或者 ∁ 整个丢了，
# 只剩下标/全集字母孤零零留在括号或等号后：
#   (\text{痌} A)          → (\complement_{U} A)
#   (\text{痧}N)          → (\complement_{U} N)
#   (\text{痌} N) ∪ (U M) → (\complement_{U} N) \cup (\complement_{U} M)
#   \left(_{U}M\right)    → \left(\complement_{U}M\right)
#   =_{U}M                → =\complement_{U}M
# 只在集合运算语境里动，且其后必须紧跟集合操作数；\text{或} / \text{且} 这类
# 正常文字组不在字形白名单里，绝不误伤。
_OCR_COMPLEMENT_CHARS = "痌痠痧癥"
_TEXT_COMPLEMENT = re.compile(
    r"\\text\s*\{\s*(?P<char>[" + _OCR_COMPLEMENT_CHARS + r"])\s*\}"
)
_ORPHAN_COMPLEMENT = re.compile(
    r"(?P<lead>[(=]|\\left\s*\()\s*(?:"
    r"_\s*(?:\{\s*(?P<sub_braced>[A-Z])\s*\}|\s*(?P<sub_plain>[A-Z]))"
    r"|(?P<bare_sub>U))(?=\s*(?:[A-Z]|\\left\b))"
)
_EXISTING_COMPLEMENT_SUB = re.compile(
    r"\\complement\s*_\s*(?:\{\s*([A-Z])\s*\}|\s*([A-Z]))"
)


def _missing_complement_subscript(segment: str) -> str:
    """同段里已有补集下标（含缺底残渣）时借来给无下标的 \\text{痌} 兜底。"""
    found: set[str] = set()
    for match in _EXISTING_COMPLEMENT_SUB.finditer(segment):
        found.add(match.group(1) or match.group(2) or "")
    for match in _ORPHAN_COMPLEMENT.finditer(segment):
        sub = match.group("sub_braced") or match.group("sub_plain") or match.group("bare_sub")
        if sub:
            found.add(sub)
    found.discard("")
    return next(iter(found)) if len(found) == 1 else ""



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


_BIG_SET_OP = re.compile(r"\\big(?P<kind>cap|cup)(?![A-Za-z])")
# 合法的 n 元写法都带上下限（或显式 \limits）；有这些标记一律不碰。
_BIG_SET_LIMITS = re.compile(r"\s*(?:\\limits\b|\\nolimits\b|[_^])")


def _has_left_operand(text: str, end: int) -> bool:
    r"""\bigcap/\bigcup 左边是不是集合操作数（``A``、``)``、``}``），
    且不是 ``\in`` 这类命令的末尾字母。"""
    left = text[:end].rstrip()
    if not left:
        return False
    char = left[-1]
    if char in ")]}":
        return True
    if not char.isalnum():
        return False
    index = len(left) - 1
    while index >= 0 and left[index].isalnum():
        index -= 1
    return index < 0 or left[index] != "\\"


def _has_right_operand(text: str, start: int) -> bool:
    r"""右边要接集合操作数；``+ - = , ; ) ] }`` 等收尾符号不算。"""
    rest = text[start:].lstrip()
    if not rest:
        return False
    return rest[0] not in "+-=,;)}]"


def _binary_set_ops(segment: str) -> tuple[str, bool]:
    r"""二元语境下的 ``\bigcap`` / ``\bigcup`` 收敛成 ``\cap`` / ``\cup``。

    Word 公式把二元交并也写成 N 元运算符（``A\bigcap B``），MinerU/直取照抄；
    带上下限的合法 N 元写法（``\bigcap_{i=1}^{n}``、``\bigcup\limits_{...}``）
    原样保留。只在数学段内、文字组之外动手，幂等。
    """
    if "\\bigcap" not in segment and "\\bigcup" not in segment:
        return segment, False
    protected = _protected_spans(segment)
    edits: list[tuple[int, int, str]] = []
    for match in _BIG_SET_OP.finditer(segment):
        if _overlaps(match.start(), match.end(), protected):
            continue
        if _BIG_SET_LIMITS.match(segment, match.end()):
            continue
        if not _has_left_operand(segment, match.start()):
            continue
        if not _has_right_operand(segment, match.end()):
            continue
        edits.append((match.start(), match.end(), "\\" + match.group("kind")))
    if not edits:
        return segment, False
    pieces: list[str] = []
    cursor = 0
    for start, end, replacement in edits:
        pieces.append(segment[cursor:start])
        pieces.append(replacement)
        cursor = end
    pieces.append(segment[cursor:])
    return "".join(pieces), True


# ------------------------------------------- 集合包含关系（2026-12-17）
# 异体写法（\subseteqq、\subsetneqq、\varsubsetneq 及 Unicode ⊆ ⊊ ⊇ ⊋ 等）
# 统一收敛到 \subseteq / \subsetneq / \supseteq / \supsetneq。\subset/\supset
# 是字典独立条目，不并进来；文字组内、不认识的命令原样保留；幂等。
_SET_INCLUSION_COMMANDS: dict[str, str] = {
    "subseteqq": "subseteq",
    "subsetneqq": "subsetneq",
    "varsubsetneq": "subsetneq",
    "varsubsetneqq": "subsetneq",
    "supseteqq": "supseteq",
    "supsetneqq": "supsetneq",
    "varsupsetneq": "supsetneq",
    "varsupsetneqq": "supsetneq",
}
_SET_INCLUSION_GLYPHS: dict[str, str] = {
    "⊆": "\\subseteq", "⫅": "\\subseteq",
    "⊊": "\\subsetneq", "⫋": "\\subsetneq",
    "⊇": "\\supseteq", "⫆": "\\supseteq",
    "⊋": "\\supsetneq", "⫌": "\\supsetneq",
}
_SET_INCLUSION = re.compile(
    r"\\(?P<cmd>" + "|".join(
        sorted(_SET_INCLUSION_COMMANDS, key=len, reverse=True)) + r")(?![A-Za-z])"
    r"|(?P<glyph>[" + "".join(_SET_INCLUSION_GLYPHS) + r"])"
)


def _set_inclusion(segment: str) -> tuple[str, bool]:
    r"""数学段内把集合包含关系的异体写法收敛成四条标准命令。"""
    if not _SET_INCLUSION.search(segment):
        return segment, False
    protected = _protected_spans(segment)
    edits: list[tuple[int, int, str]] = []
    for match in _SET_INCLUSION.finditer(segment):
        if _overlaps(match.start(), match.end(), protected):
            continue
        if _escaped(segment, match.start()):
            continue
        cmd = match.group("cmd")
        if cmd is not None:
            replacement = "\\" + _SET_INCLUSION_COMMANDS[cmd]
        else:
            replacement = _SET_INCLUSION_GLYPHS[match.group("glyph")]
        if segment[match.start():match.end()] == replacement:
            continue
        edits.append((match.start(), match.end(), replacement))
    if not edits:
        return segment, False
    pieces: list[str] = []
    cursor = 0
    for start, end, replacement in edits:
        pieces.append(segment[cursor:start])
        pieces.append(replacement)
        cursor = end
    pieces.append(segment[cursor:])
    return "".join(pieces), True


def _complement(segment: str, context: bool = False) -> tuple[str, bool]:
    r"""数学段内的补集误识 → \complement；偏导 \partial 不动。

    context 是「这一带是不是集合运算语境」的预判（调用方按前后文算好）；
    裸 \partial 与 o/O/Q 形态只在段内或附近有集合运算记号、或紧跟集合操作数时才动，
    拿不准的原样保留。
    """
    has_accent = _ACCENT_COMPLEMENT.search(segment) is not None
    has_accent_cmd = _ACCENT_COMPLEMENT_CMD.search(segment) is not None
    has_text_ocr = _TEXT_COMPLEMENT.search(segment) is not None
    has_orphan = _ORPHAN_COMPLEMENT.search(segment) is not None
    if ("\\partial" not in segment and not has_accent and not has_accent_cmd
            and not has_text_ocr and not has_orphan):
        return segment, False
    protected = _protected_spans(segment)
    context = context or _SET_CONTEXT.search(segment) is not None
    edits: list[tuple[int, int, str]] = []
    # ③ 补集被 OCR 成疒部汉字塞进 \text{}：只在集合语境、且紧跟集合操作数时改；
    #    下标缺失时从同段已有补集下标借（如 (\text{痌} A)\cap (_U B) → U）。
    if context and has_text_ocr:
        inferred = _missing_complement_subscript(segment)
        for match in _TEXT_COMPLEMENT.finditer(segment):
            subscript = _read_subscript(segment, match.end())
            if subscript is None:
                content, end = None, match.end()
            else:
                content, end = subscript
            if not (_SET_OPERAND.match(segment, end)
                    or _ACCENT_OPERAND.match(segment, end)):
                continue
            sub = (content or "").strip() or inferred
            replacement = "\\complement" + ("_{" + sub + "}" if sub else "")
            edits.append((match.start(), end, replacement))
    # ④ ∁ 本体丢了，只剩 `(_U B)` / `(U M)` / `=_{U}M` 这类残渣：补回 \complement_{U}。
    if context and has_orphan:
        for match in _ORPHAN_COMPLEMENT.finditer(segment):
            if _overlaps(match.start(), match.end(), protected):
                continue
            sub = (match.group("sub_braced") or match.group("sub_plain")
                   or match.group("bare_sub") or "").strip()
            if not sub:
                continue
            replacement = match.group("lead") + "\\complement_{" + sub + "}"
            edits.append((match.start(), match.end(), replacement))
    # ① 已经写明 \complement 的装饰噪声：去掉装饰，下标原样搬到 \complement。
    if has_accent_cmd:
        for match in _ACCENT_COMPLEMENT_CMD.finditer(segment):
            if _overlaps(match.start(), match.end(), protected):
                continue
            subscript = _read_subscript(segment, match.end())
            if subscript is None:
                content, end = None, match.end()
            else:
                content, end = subscript
            replacement = "\\complement"
            if content is not None:
                replacement += "_{" + content.strip() + "}"
            edits.append((match.start(), end, replacement))
    # ② Word 字形/花体把 ∁ 渲染成 o/O/Q/C：装饰命令包住的字母只有集合语境或
    #    紧跟集合操作数时才收。
    if has_accent:
        for match in _ACCENT_COMPLEMENT.finditer(segment):
            if _overlaps(match.start(), match.end(), protected):
                continue
            subscript = _read_subscript(segment, match.end())
            if subscript is None:
                content, end = None, match.end()
            else:
                content, end = subscript
            if not (context or _ACCENT_OPERAND.match(segment, end)):
                continue
            replacement = "\\complement"
            if content is not None:
                replacement += "_{" + content.strip() + "}"
            edits.append((match.start(), end, replacement))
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
    edits.sort(key=lambda edit: edit[0])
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


# ------------------------------------------------------- 跨段定界符（2026-12-08）
#
# MinerU 会把一对定界符中间的式子用 $ 劈开：
#
#     $\left\{x\mid x>1$ 或 $x<-\dfrac{1}{a}\right\}$
#
# 两段各自缺一半定界符，MathJax 两边都报错（Extra \left or missing \right /
# Missing \left or extra \right），渲染层只能退回源码——老师看到的是一坨 LaTeX。
# 段内归一救不了：坏的是「一段数学被拆成两段」这件事本身。
#
# 判定（四条同时满足才动）：
#   ① 同一行相邻的两个行内数学段（中间没有换行，$$ 块与未闭合段不参与）；
#   ② 前段缺定界符（\left 多于 \right，或 { 多于 }），后段正好相反；
#   ③ 两段之间只隔着短连接词（或/且/、/，/；/及/与/和，去空白后不超过 6 字）；
#   ④ 该行 $ 的个数是偶数（奇数说明整行结构就坏了，不猜）。
# 只有一种修法：合并成一段，连接词包进 \text{}；接缝处那个裸花括号
# （OCR 丢了反斜杠的 \{ / \}）补回反斜杠，集合花括号才看得见。
# 合并后仍不配对就原样保留——缺的 \right 是猜不出来的，留给
# question_parser.sanity_check 的 unbalanced_left_right / unbalanced_braces 报体检，
# 不在这儿自创修复。幂等：修好的段两边都配平，再跑不命中。

_LEFT_CMD = re.compile(r"\\left(?![A-Za-z])")
_RIGHT_CMD = re.compile(r"\\right(?![A-Za-z])")
# 两段之间允许出现的连接词；连空白一起去掉再比，长度上限另算。
_JOIN_CHARS = frozenset("或且、，,；;及与和")
_JOIN_LIMIT = 6


def _outside(pattern: re.Pattern[str], segment: str,
             protected: list[tuple[int, int]]) -> int:
    r"""数 pattern 的命中数，\text{} 等文字组里的不算。"""
    return sum(1 for match in pattern.finditer(segment)
               if not _overlaps(match.start(), match.end(), protected))


def _delimiter_tail(segment: str, start: int) -> int:
    r"""\left / \right 之后那个定界符（\{ \} { } | . 等）的尾后位置。"""
    cursor = _skip_ws(segment, start)
    if segment.startswith("\\{", cursor) or segment.startswith("\\}", cursor):
        return cursor + 2
    if cursor < len(segment) and segment[cursor] in "{}":
        return cursor + 1
    return cursor


def _brace_gap(segment: str, protected: list[tuple[int, int]]) -> int:
    r"""{ 与 } 的差额（裸写的与 \{ \} 都算），文字组里的不算。

    文字组自带配对的花括号，进出相抵，跳过只是省事。
    """
    spans = list(protected)
    opens = 0
    closes = 0
    index = 0
    while index < len(segment):
        while spans and index >= spans[0][1]:
            spans.pop(0)
        if spans and spans[0][0] <= index < spans[0][1]:
            index = spans[0][1]
            continue
        char = segment[index]
        if char == "\\":
            name, tail = _read_command(segment, index)
            if name in ("left", "right"):
                # \left\{ / \right\} 的花括号是定界符参数，不是一个组，
                # 不参与配对——否则 \left\{x\right. 这种合法单边定界会被误判成缺括号。
                index = _delimiter_tail(segment, tail)
                continue
            following = segment[index + 1:index + 2]
            if following == "{":
                opens += 1
            elif following == "}":
                closes += 1
            index += 2
            continue
        if char == "{":
            opens += 1
        elif char == "}":
            closes += 1
        index += 1
    return opens - closes


def _delimiter_gap(segment: str) -> tuple[int, int]:
    r"""段内缺多少定界符（不含 $）：(缺的 \right 数, 缺的 } 数)；多出来的记负数。"""
    protected = _protected_spans(segment)
    return (_outside(_LEFT_CMD, segment, protected)
            - _outside(_RIGHT_CMD, segment, protected),
            _brace_gap(segment, protected))


def _mirror(gap: tuple[int, int], other: tuple[int, int]) -> bool:
    r"""前段缺的正好由后段多出来的补上：本段两项都非负且至少缺一项，
    后段两项都非正且至少多一项。"""
    if gap[0] < 0 or gap[1] < 0 or other[0] > 0 or other[1] > 0:
        return False
    return bool((gap[0] or gap[1]) and (other[0] or other[1]))


def _unmatched_braces(segment: str,
                      protected: list[tuple[int, int]]) -> tuple[list[int], list[int]]:
    r"""没配上对的花括号位置：(缺右括号的左括号, 多出来的右括号)。"""
    spans = list(protected)
    stack: list[int] = []
    extra_closes: list[int] = []
    index = 0
    while index < len(segment):
        while spans and index >= spans[0][1]:
            spans.pop(0)
        if spans and spans[0][0] <= index < spans[0][1]:
            index = spans[0][1]
            continue
        char = segment[index]
        if char == "\\":
            name, tail = _read_command(segment, index)
            if name in ("left", "right"):
                index = _delimiter_tail(segment, tail)
                continue
            following = segment[index + 1:index + 2]
            if following == "{":
                stack.append(index + 1)
            elif following == "}":
                if stack:
                    stack.pop()
                else:
                    extra_closes.append(index + 1)
            index += 2
            continue
        if char == "{":
            stack.append(index)
        elif char == "}":
            if stack:
                stack.pop()
            else:
                extra_closes.append(index)
        index += 1
    return stack, extra_closes


def _escape_seam(segment: str, positions: list[int]) -> str:
    r"""接缝处裸写的 { / } 补回反斜杠；已经是 \{ \} 的原样。"""
    chars = list(segment)
    for index in positions:
        if index > 0 and segment[index - 1] == "\\":
            continue
        chars[index] = "\\" + chars[index]
    return "".join(chars)


def _repair_pair(head: str, connector: str, tail: str) -> str | None:
    r"""两段接成一段（不含 $）；接完仍不配对返回 None，原样保留。"""
    unmatched_opens, _ = _unmatched_braces(head, _protected_spans(head))
    _, unmatched_closes = _unmatched_braces(tail, _protected_spans(tail))
    joined = (_escape_seam(head, unmatched_opens)
              + ("\\text{" + connector + "}" if connector else "")
              + _escape_seam(tail, unmatched_closes))
    return joined if _delimiter_gap(joined) == (0, 0) else None


def _line_odd_dollars(text: str, index: int) -> bool:
    r"""index 所在那一行的 $ 是不是奇数个（\$ 不算定界符）。"""
    start = text.rfind("\n", 0, index) + 1
    end = text.find("\n", index)
    line = text[start:len(text) if end < 0 else end]
    count = 0
    cursor = 0
    while cursor < len(line):
        if line[cursor] == "\\":
            cursor += 2
            continue
        if line[cursor] == "$":
            count += 1
        cursor += 1
    return count % 2 == 1


def _merge_split_spans(text: str) -> tuple[str, bool]:
    r"""同一行被 $ 劈开的数学段合并回一段；返回 (新文本, 有没有动过)。"""
    from app.core.content import latex_style_dict as style

    changed = False
    for _round in range(len(text) // 4 + 2):
        spans = [span for span in style.math_spans(text) if not span[2]]
        merged = False
        for index in range(len(spans) - 1):
            left, right = spans[index], spans[index + 1]
            head = text[left[0]:left[1]]
            tail = text[right[0]:right[1]]
            if head.startswith("$$") or tail.startswith("$$"):
                continue
            gap = text[left[1]:right[0]]
            if "\n" in gap or "\r" in gap or _line_odd_dollars(text, left[0]):
                continue
            connector = gap.strip()
            if (len(connector) > _JOIN_LIMIT
                    or any(char not in _JOIN_CHARS for char in connector)):
                continue
            if not _mirror(_delimiter_gap(head[1:-1]), _delimiter_gap(tail[1:-1])):
                continue
            body = _repair_pair(head[1:-1], connector, tail[1:-1])
            if body is None:
                continue
            text = text[:left[0]] + "$" + body + "$" + text[right[1]:]
            changed = merged = True
            break
        if not merged:
            break
    return text, changed


def normalize_span(segment: str, context: bool = False) -> tuple[str, list[str]]:
    r"""处理一个已切好的数学段（含 $ 定界符）；返回 (新段, 命中规则名)。

    context 是调用方按整段文本算出的「集合运算语境」，只在收裸 \partial 时用。
    """
    rules: list[str] = []
    segment, env_hit = _cases_envs(segment)
    if env_hit:
        rules.append("cases_env")
    segment, log_hit = _log_functions(segment)
    if log_hit:
        rules.append("log_function")
    segment, cases_hit = _cases(segment)
    if cases_hit:
        rules.append("cases")
    segment, right_hit = _right_delimiters(segment)
    if right_hit:
        rules.append("right_delimiter")
    segment, set_hit = _number_sets(segment)
    if set_hit:
        rules.append("number_set")
    segment, big_hit = _binary_set_ops(segment)
    if big_hit:
        rules.append("set_operator")
    segment, inclusion_hit = _set_inclusion(segment)
    if inclusion_hit:
        rules.append("set_inclusion")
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
    """同 normalize，另交命中规则名（delimiter_split / cases / number_set /
    set_operator / set_inclusion / complement），供清洗口回话术。"""
    if not isinstance(text, str):
        return "", []
    from app.core.content import latex_style_dict as style

    text, merged = _merge_split_spans(text)
    rules: list[str] = ["delimiter_split"] if merged else []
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
