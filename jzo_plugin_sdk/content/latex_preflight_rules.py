"""导出前 LaTeX 预检/自愈层（规则后半：R9 补集、R10 裸变量、总入口）。

源自 JudgePeach/math-question-bank，AGPL-3.0-only，已修改。
参考文件：``mathbank/latex_preflight.py``。按 500 行红线拆分为
``latex_preflight_core.py``（R1-R6）与本文件；规则实现未改。
"""

from __future__ import annotations

import re

from . import latex_preflight_core as _core

globals().update({k: v for k, v in vars(_core).items() if not k.startswith("__") and k not in globals()})


# ---------------------------------------------------------------------------
# R9 补集符号 ∁ 的字形错乱（2026-10-19 大庆卷第 2 题实测）
# ---------------------------------------------------------------------------
# 原卷的「∁_R(A)」是补集号，MinerU 按字形映射常给出三种坏形态：
#   \check{\partial}_{R}(A\cap B)   —— 认成「带帽的偏导号」
#   \check{\mathrm{o}}_{\mathrm{R}} —— 认成「带帽的字母 o」（同一卷重跑换版本后就这样）
#   \partial_{R}(A)                —— 帽子整个丢了
# XeLaTeX 不会报错（\partial、\check 都是合法宏），于是卷面安静地排出
# 「ȯ_R(A∩B)」「∂_R(A∩B)」——教师看到的是错的集合运算。补集号 \complement 由 amssymb
# 提供，导出模板（paper_helper / word_export_helper）都已 \usepackage{amssymb}。
#
# 判据刻意收紧，偏导号是微积分的正常符号，绝不能一律改写：
#   1) \check{...} 里只可能是 \partial 或字母 o（含 \mathrm/\mathbb 包法），
#      且后面紧跟 _{下标} 或 ( ——\check{A} 这类「点的记号」不在此列；
#   2) 裸 \partial 只在「下标是数集字母 R/N/Z/Q/U（可带 \mathbf 等字体包装）」时改写，
#      \partial_{x}、\frac{\partial y}{\partial x} 这些偏导写法一个都不碰。
_CHECK_COMPLEMENT_RE = re.compile(
    r"\\check\s*\{\s*(?:\\partial|\\(?:mathrm|mathbb|mathbf|operatorname)\s*\{\s*[oO]\s*\}|[oO])\s*\}"
    r"(?=\s*(?:_|[\(（]))"
)
_SET_LETTER = r"(?:\\(?:mathbf|mathrm|mathbb)\s*\{\s*[RNZQU]\s*\}|[RNZQU])"
_PARTIAL_COMPLEMENT_RE = re.compile(
    r"\\partial(?=\s*_\s*(?:\{" + _SET_LETTER + r"\}|" + _SET_LETTER + r"))"
)


# lambda 替换：字符串替换会先把反斜杠交给 re 解释（bad escape），换成图里的字面量最稳。
_COMPLEMENT_MACRO = "\\complement"


def repair_complement_glyphs(text: str) -> tuple[str, int, list[str]]:
    r"""把 MinerU 误映射的补集号还原成 \complement（R9）。"""
    if not text:
        return text, 0, []
    samples: list = []
    count = 0
    for pattern in (_CHECK_COMPLEMENT_RE, _PARTIAL_COMPLEMENT_RE):
        matches = list(pattern.finditer(text))
        if not matches:
            continue
        count += len(matches)
        if len(samples) < MAX_NOTE_SAMPLES:
            for m in matches[: MAX_NOTE_SAMPLES - len(samples)]:
                start = max(0, m.start() - 6)
                samples.append(text[start:m.end() + 12].strip())
        text = pattern.sub(lambda m: _COMPLEMENT_MACRO, text)
    return text, count, samples



# ---------------------------------------------------------------------------
# R10 裸变量的数学定界符（技术债 #36）
# ---------------------------------------------------------------------------
# 「若 p 是 q 的充分不必要条件」里的 p、q 是数学命题变元，但字符层的高置信度判据要求
# run 里带运算符或控制命令（= 、< 、^ 、\frac …），单个字母不算数学串，于是它们以**正文字面
# 形态**入库：卷面上是与中文同字号的正体 p，和旁边的 $f(x)$、$a$ 明显不是一套东西，
# Word 导出与 MathJax 预览也跟着不一致。
#
# 判据（四条同时成立才包，任一条不过就放行）：
#   ① 字母单独成词：左右紧邻都不许是字母/数字（app 的 p、pH 的 p、x2 一律不碰），
#      也不许是 ``\``、``$``、``_``、``^``、``{``、``}``、``%`` 这类结构字符
#      —— 于是 ``\p`` 与已在数学态里的 ``$p$`` 天然被排除，也保证本规则**幂等**；
#   ② 至少一侧（跳过空格后）是中文字符或全角标点：英文句子里的孤立字母不会被包；
#   ③ 小写按 ①②④ 直接包；大写单字母歧义大（既可能是集合名「集合 A」，也可能是选项标号
#      「A．4」、作答括号「（A）」或全大写缩写「PDF」「AI」），因此额外要求
#      「汉字 + 单个大写字母」这一无歧义形态，五条否决守卫见
#      :func:`_bare_upper_is_math_letter`；
#   ④ 不在已有数学区里（$...$ / $$...$$ / \(...\) / \[...\] 与 equation、align 一类行式
#      环境）：数学态里的字母本就是斜体，而 MinerU 会把中文连接词写在公式**内部**
#      （存量 id=200：``$A\otimes B=\{x\mid x\in A\cup B 且 x\notin A\cap B\}$``），
#      在这里补 $ 等于提前关掉定界符，会把整条公式炸成文本。
# 单位形态（「5 m」）与函数名后的变元（「sin x」）靠「跳过空格后仍贴 ASCII 字母/数字」
# 这条邻位判据挡掉。
_BARE_VAR_RE = re.compile(r"[a-z]")
# 大写单字母（集合 / 点 / 曲线 / 事件名）：与小写同一条链，但判据更严。
_BARE_UPPER_RE = re.compile(r"[A-Z]")
# 紧邻处出现即否决的字符：单词的一部分、LaTeX 命令、已有数学定界符/结构件。
_BARE_VAR_REJECT_NEIGHBOR = set("\\$_{}^%&~") | set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789")
# 大写单字母**紧跟**这些标点即否决：那是选项标号（``A．4``）、枚举（``A、B``）
# 或作答括号里的字母（``（A）``），不是要包数学斜体的变量。
# ⚠️ 半角/全角**逗号不在本列**：「对于 A，集合 M 中的元素」里的 A 后面正是逗号，
# 那种形态该包；真正的枚举（``A，B，C``）交给「跳过分隔符后紧跟 ASCII 字母」那条否决，
# 否则同一串枚举只包头一个，卷面就变成「一半斜体一半正体」。
_UPPER_LABEL_PUNCT = set(".．、:：)）】")
# 左邻扫描允许跳过的书写噪声（空格、冒号与枚举逗号）。
_UPPER_LEFT_SKIP = " ：:，、,"
# 右邻扫描允许跳过的枚举分隔符：跳过之后若是 ASCII 字母，说明这是一串枚举，整串放行。
_UPPER_RIGHT_SKIP = " ，、,"
# 汉字本体（**不含**全角标点）：大写规则的左邻判据。左邻必须是汉字，
# 「200 W」「全国·A卷」「维生素 C 片」这类形态因此一律放过。
_CJK_IDEOGRAPH_RE = re.compile(r"[\u4e00-\u9fff]")
# 「标签句式」：紧跟在这些词后面的大写单字母是**编号 / 卷面答案字母**，不是数学对象：
# - 答案宣告（``故选：D`` / ``应选 B`` / ``填 A``）：``paper_helper`` 的答案字母提取与
#   ``figure_repair`` 的解析带定位都靠这类句式收口，包成 ``$D$`` 等于动结构契约；
# - 命名编号（``题目 A`` / ``试卷 B`` / ``见右图 C`` / ``选项 D`` / ``第 2 组 A``）：
#   那是标签，排成斜体反而像漏了定界符的公式。
# 本判据只作用在大写分支，所以「集合 A」「点 P」「对于 A，集合 M」「A 和 B」照常收。
_UPPER_TAG_CONTEXT_RE = re.compile(
    r"(?:题目|题|试卷|卷|插图|图|表格|表|类型|型|选项|项|编号|号|小组|组|级别|级|档次|档|"
    r"份|故选|应选|答案为|答案|选择|选|填)$"
)
# 集合名成串出现：「集合 A, B」「求集合A，B；」「全集U，集合M，N」。
# 逐字母的大写分支为了不把枚举包成「一半斜体一半正体」，对「跳过分隔符后仍是 ASCII
# 字母」的整串放行；但集合语境里整串**每一枚都是数学对象**。这里只在集合类关键词
# 紧邻处补一条判据：「元素与集合的关系判断A、C、D」前面隔着「判断」，不在此列。
# 只收单字母，``PDF``/``AI`` 这类连续缩写天然不匹配。
_SET_KEYWORD = r"(?:集合|全集|子集|补集|交集|并集|空集|数集|点集)"
_SET_LETTER_RUN_RE = re.compile(
    r"(?P<kw>" + _SET_KEYWORD + r")[ \t]*(?:分别)?(?:为|是)?[ \t]*"
    r"(?P<letters>[A-Z](?:[ \t]*(?:[、,，/|]|和|与|及)[ \t]*[A-Z])*)"
)
# 集合串里 ``、`` 是列表分隔符而不是选项标号，所以这条判据不含 ``、``。
_SET_LETTER_BAD_PUNCT = set(".．:：)）】")


# 数学区定界符与行式数学环境：R10 用它判断字母是否已经在数学态里。
_MATH_DELIMS = (("$$", "$$"), (r"\[", r"\]"), (r"\(", r"\)"), ("$", "$"))
_MATH_ENV_RE = re.compile(
    r"\\begin\{(equation|eqnarray|align|alignat|flalign|gather|multline|math|displaymath)\*?\}"
    r".*?\\end\{\1\*?\}",
    re.S,
)


# _CJK_LIKE 本身已经是字符类（自带方括号），再套一层会变成嵌套集合、判据全灭。
_CJK_CHAR_RE = re.compile(_CJK_LIKE)


def _is_ascii_alnum(ch: str) -> bool:
    return bool(ch) and ch.isascii() and ch.isalnum()


def _is_cjk_like(ch: str) -> bool:
    return bool(ch) and bool(_CJK_CHAR_RE.match(ch))


def _neighbor(text: str, index: int, step: int) -> str:
    """沿 step 方向跳过空格后的第一个有意义字符（越界返回空串）。"""
    j = index
    while 0 <= j < len(text) and text[j] == " ":
        j += step
    return text[j] if 0 <= j < len(text) else ""


def _tex_is_escaped(text: str, index: int) -> bool:
    """index 处的字符前有奇数个反斜杠即为「被转义」，此时它不是定界符。"""
    backslashes = 0
    cursor = index - 1
    while cursor >= 0 and text[cursor] == "\\":
        backslashes += 1
        cursor -= 1
    return backslashes % 2 == 1


def _math_region_flags(text: str) -> bytearray:
    r"""逐字符标记「已经在数学区里」，供 R10 避让。

    定界符按就近配对（与 ``lecture_export.split_math`` 同一模型）：库里存量数据有
    落单的 ``$``，配不上对就当正文字面放过——若按奇偶一刀切，一个脏 ``$`` 会把后面
    整页正文都当成数学区，规则当场失效，得不偿失。
    """
    flags = bytearray(len(text))
    cursor = 0
    length = len(text)
    while cursor < length:
        for opening, closing in _MATH_DELIMS:
            if not text.startswith(opening, cursor) or _tex_is_escaped(text, cursor):
                continue
            end = text.find(closing, cursor + len(opening))
            while end >= 0 and _tex_is_escaped(text, end):
                end = text.find(closing, end + len(closing))
            if end < 0:
                continue
            end += len(closing)
            flags[cursor:end] = b"\x01" * (end - cursor)
            cursor = end
            break
        else:
            cursor += 1
    for env in _MATH_ENV_RE.finditer(text):
        flags[env.start():env.end()] = b"\x01" * (env.end() - env.start())
    return flags


def math_region_flags(text: str) -> bytearray:
    """公开包装：逐字符标记「已经在数学区里」（私有实现见 :func:`_math_region_flags`）。

    入库层的解析板块标题扁平化要用它避开 ``$...$`` 里的 ``【】``（那是 MinerU 把中文
    写进公式内部的形态，在数学区里插 ``**加粗**`` 会把定界符炸成文本）。
    """
    return _math_region_flags(text)


def _prev_skipping(text: str, index: int, skip: str) -> str:
    """向左跳过 ``skip`` 里的字符后的第一个字符（越界返回空串）。

    与 :func:`_neighbor` 的差别只在「允许跳过的字符」：大写规则要连全角/半角冒号一起
    跳过，才能把 ``故选：D`` 的左邻认成汉字「选」（该包），而把 ``【答案】：D`` 的左邻
    认成 ``】``（答案标记契约，绝不能包，否则教师版答案字母提取会失配）。
    """
    j = index
    while 0 <= j < len(text) and text[j] in skip:
        j -= 1
    return text[j] if j >= 0 else ""


def _next_skipping(text: str, index: int, skip: str) -> str:
    """向右跳过 ``skip`` 里的字符后的第一个字符（越界返回空串）。"""
    j = index
    while 0 <= j < len(text) and text[j] in skip:
        j += 1
    return text[j] if j < len(text) else ""


def _bare_upper_is_math_letter(text: str, start: int, end: int, flags) -> bool:
    r"""判断这个裸大写单字母是不是集合 / 点 / 曲线 / 事件名（R10 大写分支）。

    「集合分别为 A 和 B」里的 A、B 是数学对象，库里却以正文字面形态入库，卷面上与旁边的
    $A$ 不是一套字形。但大写单字母的歧义远大于小写，所以五条否决守卫**任一命中就放行**
    （宁漏不错）：
      ① 不在已有数学区里，且左右紧邻不是字母/数字/结构字符 —— 于是 ``PDF``、``AI``、
         ``x2``、``\alpha``、``$A$`` 天然免疫（第二个字母紧邻第一个字母）；
      ② 字母**紧跟**``.．、:：）】``的不包 —— 那是选项标号 ``A．4``、枚举 ``A、B``、
         作答括号 ``（A）`` 或 ``【答案】D``（答案字母由 ``paper_helper`` 按标记提取，
         包成 ``$D$`` 会让提取失配）；
      ③ 左邻（跳过空格与冒号后）必须是**汉字本体**：「集合 A」「点 P」「对于 A」成立，
         「200 W」「全国·A卷」「（　）A」不成立，行首的竖排选项因此一并豁免；
      ④ 右邻（跳过空格与枚举逗号后）不许是 ASCII 字符：``A = 2`` 交给别的规则，
         ``A，B，C`` 这种枚举整串放行（只包头一个会变成一半斜体一半正体），
         行尾与换行放行（「故集合 A」要包），「对于 A，集合 M」要包。
      ⑤ 「故选：D」「题目 A」「见右图 B」「选项 C」这类**标签句式**不包：前者是卷面答案
         字母（提取契约），后者是编号，都不是数学对象（见 :data:`_UPPER_TAG_CONTEXT_RE`）。
    """
    if flags[start]:
        return False
    prev_char = text[start - 1] if start else ""
    next_char = text[end] if end < len(text) else ""
    if prev_char in _BARE_VAR_REJECT_NEIGHBOR or next_char in _BARE_VAR_REJECT_NEIGHBOR:
        return False
    if next_char in _UPPER_LABEL_PUNCT:
        return False
    left = _prev_skipping(text, start - 1, _UPPER_LEFT_SKIP)
    if not (left and _CJK_IDEOGRAPH_RE.match(left)):
        return False
    # 标签句式（答案宣告 / 命名编号）不包，见 _UPPER_TAG_CONTEXT_RE。
    if _UPPER_TAG_CONTEXT_RE.search(text[:start].rstrip(_UPPER_LEFT_SKIP)):
        return False
    right = _next_skipping(text, end, _UPPER_RIGHT_SKIP)
    if right and right not in "\n\r" and right.isascii():
        return False
    return True


def _set_letter_run_spans(text: str, flags) -> list[tuple[int, int]]:
    r"""集合类关键词紧邻的裸大写字母逐枚给出待包裹区间。

    与 :func:`_bare_upper_is_math_letter` 的唯一区别在「枚举」这条否决上：集合语境
    允许 ``集合 A、B`` 这种以 ``、``/逗号/「和」分隔的字母串**逐枚**包裹，但绝不把
    分隔符一起包进同一个 ``$...$``。连续缩写（``PDF``）不匹配；字母串末尾紧跟 ASCII
    （``集合 A = …``、``集合AB``）时整串放行，交给别的规则。
    """
    spans: list[tuple[int, int]] = []
    for match in _SET_LETTER_RUN_RE.finditer(text):
        if flags[match.start("kw")]:
            continue
        base = match.start("letters")
        positions = [base + m.start() for m in re.finditer(r"[A-Z]", match.group("letters"))]
        if any(flags[pos] for pos in positions):
            continue
        if any(text[pos + 1:pos + 2] in _SET_LETTER_BAD_PUNCT for pos in positions):
            continue
        tail = _next_skipping(text, positions[-1] + 1, " \t")
        if tail and tail.isascii() and tail not in "\n\r":
            continue
        spans.extend((pos, pos + 1) for pos in positions)
    return spans


def wrap_bare_math_variables(text: str) -> tuple[str, int, list[str]]:
    r"""给中文语境里单独成词的裸数学字母补上 $ 定界符（R10）。

    .. note::
        「是否已经在数学区里」这条判据被入库层的解析板块标题扁平化复用
        （见 :func:`mathbank.latex_normalize.flatten_solution_headings`），
        所以 :func:`math_region_flags` 是公开函数，别再当私有实现改签名。

    两条分支（小写变量 / 大写集合名）共用「已在数学区就避让」「单独成词」这两条硬约束，
    大写分支再叠五条否决守卫，见 :func:`_bare_upper_is_math_letter`。
    """
    if not text:
        return text, 0, []
    flags = _math_region_flags(text)
    spans: list = []
    for match in _BARE_VAR_RE.finditer(text):
        start, end = match.start(), match.end()
        if flags[start]:
            continue  # 已经在数学区里：再包 $ 会把定界符配错
        prev_char = text[start - 1] if start else ""
        next_char = text[end] if end < len(text) else ""
        if prev_char in _BARE_VAR_REJECT_NEIGHBOR or next_char in _BARE_VAR_REJECT_NEIGHBOR:
            continue
        left = _neighbor(text, start - 1, -1)
        right = _neighbor(text, end, 1)
        if not (_is_cjk_like(left) or _is_cjk_like(right)):
            continue
        # 跳过空格之后仍然贴着 ASCII 字母或数字的，不包：
        #   「5 m」「2 mol」——数字打头的是单位；
        #   「sin x」「log 2 x」——前面是函数名的尾巴，包成 ``sin $x$`` 只会把
        #   「函数名正体 + 变元斜体」的毛病摆得更显眼（那属于 \sin 归一化的事）。
        if _is_ascii_alnum(left) or _is_ascii_alnum(right):
            continue
        spans.append((start, end))
    for match in _BARE_UPPER_RE.finditer(text):
        if _bare_upper_is_math_letter(text, match.start(), match.end(), flags):
            spans.append((match.start(), match.end()))
    # 集合语境里的字母串：逐枚补包，覆盖 ``集合 A, B`` 这种被「枚举」否决挡下的形态。
    spans.extend(_set_letter_run_spans(text, flags))
    if not spans:
        return text, 0, []
    pieces: list = []
    cursor = 0
    count = 0
    samples: list = []
    # 两条分支按字符命中，位置互不重叠；排序只为样例与改写顺序稳定可预期。
    for start, end in sorted(spans):
        if start < cursor:
            continue
        count += 1
        if len(samples) < MAX_NOTE_SAMPLES:
            samples.append(_sample(text[max(0, start - 12):end + 12]))
        pieces.append(text[cursor:start])
        pieces.append("$" + text[start:end] + "$")
        cursor = end
    if not count:
        return text, 0, []
    pieces.append(text[cursor:])
    return "".join(pieces), count, samples



def _note(label: str, count: int, samples: list[str]) -> str:
    parts = ["%s：%d 处" % (label, count)]
    if samples:
        parts.append("（例：" + "；".join(samples) + "）")
    return "".join(parts)


def repair_latex_before_compile(tex_content: str) -> tuple[str, list[str]]:
    """编译前跑一遍，返回 ``(改写后的源码, 人话说明列表)``。

    说明列表与讲义侧 ``X-MathBank-Export-Notes`` 同一口径：每条一句话，前端直接
    拼进 Toast，教师据此回题库修原始数据。
    """
    text = str(tex_content or "")
    if not text:
        return text, []

    notes: list[str] = []

    # 换行归一化必须排在最前：后面的跨段判据都按 LF 计算。
    text, stray_crs = _normalize_line_endings(text)
    if stray_crs:
        notes.append(
            "公式内部存在裸回车（宏名疑在入库时被转义解码打断），已归一化换行避免"
            "整卷编译中断，但公式可能缺字，请核对题库原文：%d 处" % stray_crs
        )

    text, n, samples = _restore_split_delimiters(text)
    if n:
        notes.append(_note(r"公式定界符 \left/\right 被中文打断，已并回同一公式", n, samples))

    text, n, samples = _isolate_macros_before_cjk(text)
    if n:
        notes.append(_note("宏名紧贴汉字会被 TeX 吞掉，已补 {}", n, samples))

    text, n, samples = _restore_lost_row_breaks(text)
    if n:
        notes.append(_note(r"分段公式的行分隔 \\ 在库里已丢失，已按行式环境补回", n, samples))

    text, n, samples = _join_broken_inline_math(text)
    if n:
        notes.append(_note("行内公式跨段落断裂，已并回同一段（数学内容未改）", n, samples))

    text, n, samples = _degrade_unclosed_dollars(text)
    if n:
        notes.append(_note(
            "公式在库里就缺少收尾的 $（无法安全补全），已降级成卷面字面符号以免整卷编译中断", n, samples
        ))

    # R6 放最后：它依赖 R5 之后「剩下的 $ 必成对」这个不变量。
    text, n, samples = _restore_unicode_math_symbols(text)
    if n:
        notes.append(_note("数学区里的 Unicode 符号在试卷字体中缺字形，已换成等价宏以免静默缺字", n, samples))

    # R7 必须排在 R6 后：数学区里的 ⇒⇔ 已被 R6 换成纯宏，这里只收文本区的漏网。
    text, n, samples = _replace_glyphless_arrows(text)
    if n:
        notes.append(_note(
            r"蕴含箭头 ⇒⇔ 在中文字体里亦缺字形，已换成 \ensuremath 等价宏以免静默缺字", n, samples))

    # R9 独立于其它规则：它只改写「补集号被认成偏导号/带帽 o」这一种字形错乱。
    text, n, samples = repair_complement_glyphs(text)
    if n:
        notes.append(_note(
            r"补集号 ∁ 在库里被写成了 \check{\partial}/\partial（字形映射错误），"
            r"已还原为 \complement", n, samples))

    # R8 的裸 # 判据按「\begin{document} 之后」划界，放在最后与前面规则互不干扰。
    text, n, samples = _escape_bare_hashes(text)
    if n:
        notes.append(_note(
            r"答案正文里的裸 # 是 LaTeX 保留字符，已转义为 \# 以免编译中断", n, samples))

    # R10 裸变量补 $：只处理 \begin{document} 之后的正文区，导言区的宏定义不碰。
    anchor = _BEGIN_DOC_RE.search(text)
    if anchor:
        # 从 \begin{document} 之后起算：定位样例里不该混进定界符本身，
        # 否则 Toast 会写成「例：document} 若 p 是 q …」这种看不懂的东西。
        body = text[anchor.end():]
        body, n, samples = wrap_bare_math_variables(body)
        if n:
            text = text[: anchor.end()] + body
            notes.append(_note(
                "中文语境里单独成词的数学变量没包 $（卷面会排成正体字母），已自动补上定界符",
                n, samples))

    return text, notes
