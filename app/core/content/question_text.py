"""录题文本的归一与清洗半边（纯逻辑，无 IO、无网络、无数据库）。

从 ``question_parser`` 拆出：定界符归一、脏 LaTeX 收敛与 exam-zh 源码清洗。
拆包只为压行数，口径一字不改——对外仍经 ``question_parser`` 重导出，
调用方与写作字典（``app/core/content/latex_style_dict.py``，全仓唯一一份）都不受影响。
"""

from __future__ import annotations

import re
from typing import Any

from app.core.content import (
    blank_slots, cfrac_norm, dollar_number, latex_norm, latex_style_dict,
    notation_norm, question_markup,
)
from app.core.content.section_head import (
    is_section_head, section_kind, strip_section_heads,  # noqa: F401  门面再导出
)

# 等价记号的写法字典住在 app/core/content/latex_style_dict.py——全仓唯一一份（军令 #32 · S1）。
# 这里不再重复规则表：编辑器【清洗当前题 LaTeX】与查重比对共用同一张表。


def normalize_latex(text: str) -> str:
    """定界符与等价记号归一；不动正文里的中文与人名，不改公式语义。

    记号归一由记号标准字典驱动：命令别名与关系符号都收敛到该组当前默认变体，
    库不可用时回落 ``latex_style_dict`` 的冻结静态表。查重指纹
    （``app/core/bank/engine/dedupe.py``）直接复用它。
    """
    if not isinstance(text, str):
        return ""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace("\u200b", "").replace("\ufeff", "")

    # 反斜杠定界符：\( \) → $ ；\[ \] → $$。`\\[1ex]` 这类换行间距不能被误伤。
    text = re.sub(r"(?<!\\)\\\(", "$", text)
    text = re.sub(r"(?<!\\)\\\)", "$", text)
    text = re.sub(r"(?<!\\)\\\[", "$$", text)
    text = re.sub(r"(?<!\\)\\\]", "$$", text)

    # 分数套分数先逐层落 \cfrac（台账第 58 条，清晰优先、允许撑高行距）。
    # 必须跑在 rewrite_alias_spans 之前：那一步会把 \frac 全收敛成 \dfrac，
    # 之后就再也分不出哪条是「分数链」了。
    text = cfrac_norm.promote(text)
    # 分段函数落 cases、数集统一 \mathbf{R}：结构归一走在记号别名之前，
    # 先按「取值, 条件」切好再洗 \le→\leqslant；与 latex_norm.clean、
    # latex_compare.normalize_for_compare 用的是同一条口径。
    text = notation_norm.normalize(text)
    text = latex_norm.rewrite_text_aliases(text)

    lines = [line.rstrip() for line in text.split("\n")]
    text = "\n".join(lines)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


_DELIMITER_HEADS = frozenset("([")
_CHOICES_BLOCK = re.compile(r"\\begin\{choices\}([\s\S]*?)\\end\{choices\}")
_LIST_ENV = re.compile(r"[ \t]*\\(?:begin|end)\{(?:enumerate|itemize)\}[ \t]*\n?")
_CHOICES_ITEM = re.compile(r"\\item(?![A-Za-z])\s*")
_LIST_ITEM = re.compile(r"\\item(?![A-Za-z])\s*")
_DISPLAYSTYLE = re.compile(r"\\displaystyle\s*")
_TEXT_MACROS = re.compile(r"\\(textbf|textit|emph)\{([^{}]*)\}")
_MACRO_MARK = {"textbf": "**", "textit": "*", "emph": "*"}
_WHITESPACE_DIRT = re.compile(r"[ \t]+\n|\n{3,}|\r|\u200b|\ufeff")
MAX_CLEAN_OPTIONS = 8


def _math_delimiters(text: str) -> bool:
    """有没有真正的 ``\\(`` / ``\\[`` 定界符；``\\\\[1ex]`` 里的反斜杠不算。"""
    index = 0
    while index < len(text) - 1:
        if text[index] == "\\":
            if text[index + 1] in _DELIMITER_HEADS:
                return True
            index += 2
            continue
        index += 1
    return False


def _clean_fragment(text: str, rules: list[str]) -> str:
    if _math_delimiters(text):
        rules.append("delimiters")
    if latex_style_dict.contains_alias(text):
        rules.append("symbols")
    if _DISPLAYSTYLE.search(text):
        text = _DISPLAYSTYLE.sub("", text)
        rules.append("displaystyle")

    def macro(match: re.Match[str]) -> str:
        rules.append(match.group(1))
        mark = _MACRO_MARK[match.group(1)]
        return mark + match.group(2) + mark

    text = _TEXT_MACROS.sub(macro, text)
    if _LIST_ENV.search(text):
        text = _LIST_ENV.sub("", text)
        rules.append("list")
    if _LIST_ITEM.search(text):
        text = _LIST_ITEM.sub("· ", text)
        rules.append("list")
    if _WHITESPACE_DIRT.search(text):
        rules.append("whitespace")
    normalized = normalize_latex(text)
    normalized, unwrapped = dollar_number.unwrap_bare_number_dollars(normalized)
    if unwrapped:
        rules.append("dollar_number")
    # 定界符换成 $ 之后才交给写法字典：上标补括号、\dfrac 显式参数、减号统一
    # 都只在数学段内按命令切词改写（app/core/content/latex_style_dict，全仓唯一一份字典）。
    written = latex_norm.clean(normalized)
    if written["changed"]:
        rules.extend(written["rules"])
        return written["text"]
    return normalized


def _rewrite_blank_slots(text: str, rules: list[str],
                         warnings: list[str]) -> str:
    """空位统一落成裸 ``\\fillin``（唯一识别器在 ``blank_slots``）。"""
    cleaned, found = blank_slots.rewrite(text, blank_slots.CONTEXT_KINDS)
    if cleaned != text and "fillin" not in rules:
        rules.append("fillin")
    warnings.extend(found)
    return cleaned


def clean_dirty_latex(text: Any) -> dict[str, Any]:
    """把一段脏文本收敛成契约口径的 Markdown + LaTeX，并交代改了哪几类。

    清洗范围是 paper-gen 渲染链已经认得的写法：``\\(...\\)`` / ``\\[...\\]``
    定界符、等价记号、``\\displaystyle``、各类空位、``\\textbf``/``\\textit``/
    ``\\emph`` 文本宏、列表环境，以及 ``\\begin{choices}`` 里的选项块。表格环境
    属于排版层，留给渲染端处理，清洗不猜列结构。

    空位统一走 ``blank_slots``：``\\fillin*`` / ``\\fillin[提示]`` 的星号与参数
    会被消费并给出 warning；数学段里的空位会拆开 ``$...$``，绝不产出
    ``$\\fillin$``。无题型上下文时不替老师把 ``（ ）`` 猜成填空，交给
    ``clean_answer_slot`` 按题型处理。

    写法字典（等价记号、上标补括号、``\\dfrac`` 显式参数、减号统一）不在本文件，
    统一取自 ``app/core/content/latex_style_dict.clean_for_write``——编辑器的
    【清洗当前题 LaTeX】与查重比对因此共用同一张表（军令 #32 · S1，判据 1.6）。
    返回 ``{text, changed, rules, options, warnings}``。
    """
    if not isinstance(text, str):
        return {"text": "", "changed": False, "rules": [], "options": [],
                "warnings": []}

    rules: list[str] = []
    warnings: list[str] = []
    body = text
    raw_options: list[str] = []
    block = _CHOICES_BLOCK.search(body)
    if block:
        pieces = [piece.strip() for piece in _CHOICES_ITEM.split(block.group(1))]
        raw_options = [piece for piece in pieces if piece]
        if len(raw_options) < 2:
            raw_options = []
        else:
            body = body[: block.start()] + body[block.end():]
            rules.append("choices")

    cleaned = _rewrite_blank_slots(_clean_fragment(body, rules), rules, warnings)
    options = [
        {"key": chr(ord("A") + index),
         "content": _rewrite_blank_slots(_clean_fragment(item, rules),
                                          rules, warnings)}
        for index, item in enumerate(raw_options[:MAX_CLEAN_OPTIONS])
    ]
    return {
        "text": cleaned,
        "changed": cleaned != text,
        "rules": list(dict.fromkeys(rules)),
        "options": options,
        "warnings": list(dict.fromkeys(warnings)),
    }


_ENV_BETWEEN_RE = re.compile(r"(\\end\{[A-Za-z]+\})[ \t\r\n]*(?=\\begin\{)")
_ENV_EMPTY_RE = re.compile(r"(\\begin\{([A-Za-z]+)\})[ \t\r\n]*(?=\\end\{\2\})")


def normalize_exam_source_env_spacing(text: Any) -> str:
    """环境之间不留空行；同一环境没有内容时 begin/end 之间留一个空行。"""
    out = _ENV_BETWEEN_RE.sub(r"\1\n", str(text or ""))
    return _ENV_EMPTY_RE.sub(r"\1\n\n", out)


def clean_exam_source(text: Any) -> dict[str, Any]:
    """exam-zh 源码专用清洗（军令 #32 · 1.6）：只归一写法，**绝不碰环境骨架**。

    录题画布中栏存的是 exam-zh 源码（``question`` / ``choices`` / ``problem`` /
    ``solution`` 环境、``\\fillin``、``\\item``），那是《格式宪法》的载体，不是契约正文。
    所以这一路**不复用** ``clean_dirty_latex``——那一条会把 ``\\begin{choices}`` 拆成
    选项数组、把 ``\\textbf{}`` 折成 Markdown，拿它洗源码等于把骨架拆了。

    方法集只有一处：定界符归一在 ``normalize_latex``，等价记号 / 上标补括号 /
    ``\\dfrac`` 显式参数 / 减号统一全部取自 ``app/core/content/latex_style_dict.clean_for_write``
    ——与查重比对（``bank_dedupe``）、与【清洗当前题 LaTeX】用的是同一张字典（判据 1.6）。
    空位再由 ``blank_slots`` 统一成裸 ``\\fillin``（消费星号/参数并回 warning），
    环境骨架逐字保留。插件侧因此可以把自己那份正则规则表整份删掉。

    返回 ``{text, changed, rules, unknown, warnings}``：``changed`` 是「洗前洗后逐字
    不等」，``rules`` 只作话术用途，``unknown`` 是写法字典没认出的命令名（原样保留）。
    """
    if not isinstance(text, str):
        return {"text": "", "changed": False, "rules": [], "unknown": [],
                "warnings": []}
    rules: list[str] = []
    warnings: list[str] = []
    if _math_delimiters(text):
        rules.append("delimiters")
    if latex_style_dict.contains_alias(text):
        rules.append("symbols")
    if _WHITESPACE_DIRT.search(text):
        rules.append("whitespace")
    normalized = normalize_latex(text)
    written = latex_norm.clean(normalized)
    for name in written["rules"]:
        if name not in rules:
            rules.append(name)
    cleaned = written["text"] if written["changed"] else normalized
    cleaned = _rewrite_blank_slots(cleaned, rules, warnings)
    spaced = normalize_exam_source_env_spacing(cleaned)
    if spaced != cleaned:
        cleaned = spaced
        rules.append("env_spacing")
    return {
        "text": cleaned,
        "changed": cleaned != text,
        "rules": rules,
        "unknown": written["unknown"],
        "warnings": list(dict.fromkeys(warnings)),
    }


# ---------------------------------------------------------------- 识别回填清洗（军令 #52）
#
# 识别/文字直取的最终出口共用这一份规则：作答位一律落成 exam-zh 命令、折行按句读合并、
# \Delta ABC 与 \cosC 这类漏网记号就地收敛。插件经 jzo_plugin_sdk.content.question_text
# 门面取到同一实现，不许在插件侧再抄一份正则表。

PAREN = blank_slots.PAREN
FILLIN = blank_slots.FILLIN
# 作答位命令的唯一写法在 ``blank_slots.PAREN_TOKEN``；末尾收敛与本处清洗共用一份。
_PAREN_TOKEN = re.compile(blank_slots.PAREN_TOKEN)
_MULTI_MARK_RE = re.compile(r"[（(]\s*多选\s*[）)]")

# 题干末尾的图片块：Markdown 图片 / HTML img / 识别占位（``@@JZOIMG<n>@@``）。
# 旧链路曾把图片误包成 ``$![](path)$``，这里一并剥掉定界符。图片块必须留在
# 作答位之后，且与正文之间用空行隔开（独占一行）。
_IMAGE_BLOCK_SRC = (
    r"!\[[^\]]*\]\(\s*[^)\s][^)]*\)"
    r"|<img\b[^>]*>"
    r"|@@JZOIMG\d+@@"
)
_TAIL_PUNCT = r"[ \t\u3000\xa0$。．.；;：:！!？?…，,、]"
_TRAILING_IMAGE_RE = re.compile(
    rf"(?:[ \t]*\n)*[ \t]*(?:\$[ \t]*(?P<wrapped>{_IMAGE_BLOCK_SRC})[ \t]*\$"
    rf"|(?P<bare>{_IMAGE_BLOCK_SRC}))[ \t]*"
    rf"(?P<paren>{blank_slots.PAREN_TOKEN})?"
    rf"{_TAIL_PUNCT}*\Z",
    re.I,
)


def _split_trailing_image_blocks(text: str) -> tuple[str, list[str]]:
    """把题干末尾的图片块与正文切开，返回 ``(正文, [图片引用])``。

    图片块可被 ``$...$`` 误包（旧数据）；返回的引用一律是裸 Markdown 形式。
    只认独占行（前面至少一个换行）的图，正文里的行内图不拆。
    """
    core = str(text or "").rstrip()
    blocks: list[str] = []
    while True:
        match = _TRAILING_IMAGE_RE.search(core)
        if match is None:
            return core, blocks
        blocks.insert(0, match.group("wrapped") or match.group("bare"))
        core = core[:match.start()].rstrip()


def _join_trailing_image_blocks(core: str, blocks: list[str]) -> str:
    """正文 + 空行 + 图片块：图片块永远独占一行，且排在作答位之后。"""
    if not blocks:
        return core
    body = str(core or "").rstrip()
    joined = "\n\n".join(blocks)
    return body + "\n\n" + joined if body else joined

# 卷面大题标题的识别与剥离住在同目录兄弟文件 section_head.py（2026-12-08）：
# 标题只用来定题型，剥掉的文字绝不留在题干里。识别出口与落库收口共用这一份。


def _append_fillin(text: str) -> str:
    r"""题干末尾补一个裸 ``\fillin``：公式/字母收尾留一个空格，中文直接贴着。"""
    text = text.rstrip()
    if text and text[-1].isascii() and (text[-1].isalnum() or text[-1] in "$}"):
        return text + " " + FILLIN
    return text + FILLIN

# 折行合并：句末标点收尾就不并；新编号/新环境/新选项/（多选）/【】开头也不并。
_TERMINAL = re.compile(r"[。；：！？…;:!?]\s*$")
_BLOCK_HEAD = re.compile(
    r"^\s*(?:\\begin\{|\\end\{|\\item(?![A-Za-z])|[（(]\s*\d{1,3}\s*[）)]"
    r"|\d{1,3}\s*[.．、]|[①②③④⑤⑥⑦⑧⑨⑩]|[（(]\s*多选\s*[）)]|【)")
_NUMERIC_FRAGMENT = re.compile(r"^\d{1,4}(?:\.\d{1,4})?$")

# 记号：函数名后紧跟大写变量补空格；\cosh/\sinh/\tanh 是整词命令，不在此列。
_FUNC_GLUE = re.compile(
    r"\\(arcsin|arccos|arctan|cot|sec|csc|sin|cos|tan|log|ln|lg)(?=[A-Z])")
# 三角形 / 直角三角形归一住在 question_markup.py（normalize_triangle_notation）。
# 斜杠双写是「平行」的键盘口语（MinerU 常见），数学段内落成 \parallel；URL 的 :// 不碰。
_PARALLEL = re.compile(r"(^|[^:/])//")

_KINDS = {
    "choice": "single_choice", "单选": "single_choice", "single": "single_choice",
    "multiple": "multiple_choice", "多选": "multiple_choice",
    "fill": "fill_blank", "blank": "fill_blank", "填空": "fill_blank",
    "填空题": "fill_blank",
    "proof": "proof", "证明": "proof", "解答": "solution",
}


def _kind_of(kind: Any) -> str:
    text = str(kind or "").strip().lower()
    return _KINDS.get(text, text)


def _choice_slot(text: str, multi: bool) -> str:
    r"""选择题：空括号删净后末尾只留一个作答位。

    题干不再渲染「（多选）」：题型标签已经写明多选题，卷面文字里残留的
    ``（多选）`` / ``(多选)`` 一并删掉，避免题干与题型标签重复。
    末尾已经是「一对括号、里面只有空白」（原卷手绘空位 ``(\qquad)``）时不再补
    ``\paren``；``(\qquad)\paren``、``(\qquad)(\qquad)`` 这类重复收敛成一个。
    括号里有内容（``(1,2)``）属于题面、不算作答位，原样保留。
    """
    del multi  # 入参保留给调用方兼容；多选标记不再写进题干。
    text = _MULTI_MARK_RE.sub("", text)
    core, image_blocks = _split_trailing_image_blocks(text)
    if image_blocks:
        # 末尾带图块时，图块会挡住「末尾连续作答位」的判读：原卷手绘空括号
        # （``(\quad)``）和图块后面的 ``\paren`` 会被当成两处。这里统一收口到
        # 图块之前：手绘空括号让位给 ``\paren``，图片块独占一行排在作答位之后。
        core = _PAREN_TOKEN.sub("", core).rstrip()
        core = blank_slots.strip_trailing_hand_slots(core)
        return _join_trailing_image_blocks(core + PAREN, image_blocks)
    text = core
    text = blank_slots.remove(text, blank_slots.CHOICE_KINDS).rstrip()
    text, tail = blank_slots.collapse_trailing_slots(text)
    text = text.rstrip()
    hand_slot = tail is not None and tail.kind == blank_slots.KIND_SLOT_PAREN
    if hand_slot:
        # 原卷手绘空括号（(\quad) 一族）与 \paren 是同一个作答位的两种写法：
        # 归一化统一落成 \paren 命令，只替换括号本体，保留后面的 $ 与句读。
        text = blank_slots.replace_trailing_slot(text, tail, PAREN)
        hand_slot = False
    # 末尾括号里已经有内容（`(1,2)`）：那是题面，不是作答位，不再往后堆 `\paren`。
    filled_at = blank_slots.trailing_filled_paren(text)
    kept = [False]

    def keep_first(match: re.Match[str]) -> str:
        if kept[0]:
            return ""
        kept[0] = True
        return match.group(0)

    text = _PAREN_TOKEN.sub(keep_first, text)
    if not kept[0] and not hand_slot and filled_at < 0:
        text += PAREN
    return text


def _blank_slot(text: str) -> tuple[str, list[str]]:
    r"""填空题：所有空位形态 → 裸 ``\fillin``，空位所在数学段按需拆开。"""
    return blank_slots.rewrite(text, blank_slots.SLOT_KINDS)


def finalize_answer_slots(document: Any) -> dict[str, Any]:
    r"""落库前最后一道：题干末尾的作答位只留一个，返回同一份文档（幂等）。

    整卷回填、单题 AI 识别、重切、手工保存四条入口最终都汇合到写库那一步；
    写库前对每条文档调一次本函数，于是不管前面哪条路径又把 ``\paren`` 追加
    到手绘空括号后面（``(\quad)\paren``，渲染成「( ) ( )」），落进
    ``doc_json`` 的都只有一个作答位。

    只动 ``stem``，且只认「末尾连续作答位」——与 ``clean_answer_slot`` 同一份
    ``blank_slots.collapse_trailing_slots``：括号里有内容（``(1,2)``）不是
    作答位、原样保留；已经收敛的题干再跑一次逐字不变。

    另外两种卷面残留也在这里收口（2026-12-08）：

    - 题干开头的**大题标题**（``三、填空题：本题共 3 小题…``）由
      ``strip_section_heads`` 剥掉，标题信息落回 ``type``，一个字都不留在题干里；
    - 填空题（``fill_blank``）题干里**一个作答位都没有**时补一个 ``\fillin``
      （识别常把 ``______`` 甩进下一题块），已有 ``\fillin`` / ``\paren`` /
      手绘横线的不重复补，解答/证明题一条都不补。
    """
    if not isinstance(document, dict):
        return {}
    stem = document.get("stem")
    if isinstance(stem, str) and stem:
        section = strip_section_heads(stem)
        cleaned = section["text"]
        # 整段只有一条大题标题：剥完就是空串，契约不收。原样留着（配图还在），
        # 等人工重新识别——绝不把题干清空。
        head_only = is_section_head(cleaned)
        kind = _kind_of(document.get("type"))
        if not kind and section["kind"]:
            kind = section["kind"]
            document["type"] = kind
        core, image_blocks = _split_trailing_image_blocks(cleaned)
        early = normalize_question_notation(cleaned)
        if early["changed"]:
            cleaned = early["text"]
            core, image_blocks = _split_trailing_image_blocks(cleaned)
        if image_blocks and kind in ("single_choice", "multiple_choice"):
            # 图块挡在作答位与正文之间：统一收口到图块之前，只留 \paren，
            # 图片块独占一行排在后面（与 clean_answer_slot/_choice_slot 同口径）。
            core = _PAREN_TOKEN.sub("", core).rstrip()
            core = blank_slots.strip_trailing_hand_slots(core)
            cleaned = _join_trailing_image_blocks(core + PAREN, image_blocks)
        elif image_blocks:
            core, _slot = blank_slots.collapse_trailing_slots(core)
            cleaned = _join_trailing_image_blocks(core, image_blocks)
        else:
            cleaned, slot = blank_slots.collapse_trailing_slots(cleaned)
            if kind in ("single_choice", "multiple_choice") \
                    and slot is not None \
                    and slot.kind == blank_slots.KIND_SLOT_PAREN:
                # 手绘空括号（(\quad) / (\qquad)）落库前统一落成 \paren。
                cleaned = blank_slots.replace_trailing_slot(cleaned, slot, PAREN)
        if kind in ("solution", "proof"):
            # 解答/证明题只在卷面确实写了显性空位（\fillin / 下划线 / MinerU
            # 转义的 \_\_\_\_ 等）时归一成 \fillin；不替老师追加末尾作答位。
            rewritten, _blank_warnings = blank_slots.rewrite(
                cleaned, blank_slots.CONTEXT_KINDS)
            cleaned = rewritten
        if kind == "fill_blank" and not head_only:
            # 填空题的作答横线可能整根丢掉（识别把 ______ 甩到下一题块）。
            # 题干里一个作答位都没有才补一个 \fillin；已有 \fillin / \paren /
            # 手绘横线的一律不动，解答/证明题一条都不补。
            # ``\fillinA`` 这种粘着正文的写法也算「已经有横线」：识别器不认它，
            # 但再补一根只会让题干多出一根重复的横线，宁可不动。
            if (not _PAREN_TOKEN.search(cleaned)
                    and "\\fillin" not in cleaned
                    and not blank_slots.count_blanks(cleaned)):
                cleaned = _append_fillin(cleaned)
        cleaned = standardize_math_symbols(
            normalize_math_symbols(repair_stray_dollars(cleaned))["text"])
        cleaned = normalize_question_notation(cleaned)["text"]
        if cleaned != stem:
            document["stem"] = cleaned
    solution = document.get("solution")
    if isinstance(solution, str) and solution:
        repaired = standardize_math_symbols(
            normalize_math_symbols(repair_stray_dollars(solution))["text"])
        repaired = normalize_question_notation(repaired)["text"]
        if repaired != solution:
            document["solution"] = repaired
    options = document.get("options")
    if isinstance(options, list):
        for option in options:
            if isinstance(option, dict) and isinstance(option.get("content"), str):
                content = standardize_math_symbols(
                    normalize_math_symbols(repair_stray_dollars(option["content"]))["text"])
                content = normalize_question_notation(content)["text"]
                if content != option["content"]:
                    option["content"] = content
    answer = document.get("answer")
    if isinstance(answer, dict):
        for key in ("content", "final"):
            value = answer.get(key)
            if isinstance(value, str) and value:
                cleaned = normalize_question_notation(value)["text"]
                if cleaned != value:
                    answer[key] = cleaned
    prompt = document.get("prompt")
    if isinstance(prompt, str) and prompt:
        cleaned = normalize_question_notation(prompt)["text"]
        if cleaned != prompt:
            document["prompt"] = cleaned
    return document


def clean_answer_slot(text: Any, kind: Any) -> dict[str, Any]:
    r"""按题型统一作答位：选择题 ``\paren``、填空题 ``\fillin``、解答/证明不追加。

    空位识别只有 ``blank_slots`` 一处；返回 ``{text, changed, rules, warnings}``，
    ``warnings`` 交代 ``\fillin*`` / ``\fillin[提示]`` 的参数消费。重复调用结果不变。
    """
    if not isinstance(text, str):
        return {"text": "", "changed": False, "rules": [], "warnings": []}
    kind = _kind_of(kind)
    warnings: list[str] = []
    if kind in ("single_choice", "multiple_choice"):
        out = _choice_slot(text, kind == "multiple_choice")
    elif kind == "fill_blank":
        out, warnings = _blank_slot(text)
    elif kind in ("solution", "proof"):
        # 解答/证明题卷面也可能带空位（如「补充在下面问题的 \_\_\_\_ 中」），
        # 显性空位统一落成 \fillin，但不追加末尾作答位。
        out, warnings = blank_slots.rewrite(text, blank_slots.CONTEXT_KINDS)
    else:
        out = text
    return {"text": out, "changed": out != text,
            "rules": ["answer_slot"] if out != text else [],
            "warnings": warnings}


def _is_fragment(line: str) -> bool:
    core = line.strip()
    return bool(_NUMERIC_FRAGMENT.match(core)) and sum(ch.isdigit() for ch in core) <= 4


def _join_lines(prev: str, cur: str) -> str:
    if prev and cur and prev[-1].isascii() and prev[-1].isalnum() \
            and cur[0].isascii() and cur[0].isalnum():
        return prev + " " + cur
    return prev + cur


def merge_wrapped_lines(text: Any, label: str = "") -> dict[str, Any]:
    """折行合并：上一行未以句末标点收尾、下一行也不是新编号/新结构时并回去。

    空行分段原样保留；纯短数字行视为被拆开的分数碎片，不并入上一行，进警告清单。
    返回 ``{text, changed, warnings}``。
    """
    if not isinstance(text, str):
        return {"text": "", "changed": False, "warnings": []}
    out: list[str] = []
    warnings: list[str] = []
    prev_blank = True
    barrier = False
    for order, raw in enumerate(text.split("\n"), start=1):
        line = raw.rstrip()
        if not line.strip():
            if out and out[-1] != "":
                out.append("")
            prev_blank = True
            barrier = False
            continue
        cur = line.strip()
        fragment = _is_fragment(cur)
        if prev_blank or not out or out[-1] == "":
            out.append(cur)
        elif barrier or _BLOCK_HEAD.match(line) or _TERMINAL.search(out[-1]):
            if fragment and not barrier:
                warnings.append(
                    "%s第 %d 行「%s」像被拆开的分数碎片，未并入上一行，请人工核对"
                    % (label, order, cur))
            out.append(cur)
        elif fragment:
            warnings.append(
                "%s第 %d 行「%s」像被拆开的分数碎片，未并入上一行，请人工核对"
                % (label, order, cur))
            out.append(cur)
        else:
            out[-1] = _join_lines(out[-1], cur)
        prev_blank = False
        barrier = fragment
    merged = "\n".join(out)
    merged = re.sub(r"\n{3,}", "\n\n", merged).strip()
    return {"text": merged, "changed": merged != text, "warnings": warnings}


def normalize_math_symbols(text: Any) -> dict[str, Any]:
    r"""收敛漏网记号（幂等）：

    - 三角形（含直角三角形）：``Rt△ABC`` → ``\mathrm{Rt}\triangle ABC``，
      ``△ABC`` / ``ΔABC`` / ``\Delta ABC`` / ``三角形ABC`` → ``\triangle ABC``，
      数学段外裸写的成对包上 ``$...$``，紧贴既有公式段时并进该段。
    - 数学段内：``\cosC`` → ``\cos C``，``a//b`` → ``a\parallel b``；
      ``\cosh`` 等整词命令、``\text{...}`` 文字组内原样保留。
    """
    if not isinstance(text, str):
        return {"text": "", "changed": False, "rules": []}
    original = text
    text = question_markup.normalize_triangle_notation(text)["text"]
    pieces: list[str] = []
    cursor = 0
    for start, end, _unclosed in latex_style_dict.math_spans(text):
        pieces.append(text[cursor:start])
        segment = text[start:end]
        segment = _FUNC_GLUE.sub(lambda match: "\\" + match.group(1) + " ", segment)
        segment = _PARALLEL.sub(lambda match: match.group(1) + "\\parallel ", segment)
        pieces.append(segment)
        cursor = end
    pieces.append(text[cursor:])
    out = "".join(pieces)
    return {"text": out, "changed": out != original,
            "rules": ["symbols"] if out != original else []}


def break_solution_sentences(text: Any) -> dict[str, Any]:
    r"""解析正文按句读断行：``。`` / ``；`` 后换行，「综上」前另起一行。

    只在解析（``label`` 含「解析」）走这一步。公式段 ``$...$``、``$$...$$``
    与 LaTeX 花括号组内部不插入换行，避免把公式或 ``\text{...}`` 拆坏；
    已经有换行的位置不重复插；空行与行首尾空白收敛成单换行。重复调用逐字不变。
    """
    if not isinstance(text, str) or not text:
        return {"text": "", "changed": False, "rules": []}
    protected = [False] * len(text)
    for start, end, _unclosed in latex_style_dict.math_spans(text):
        for index in range(max(0, start), min(len(text), end)):
            protected[index] = True
    pieces: list[str] = []
    brace_depth = 0
    index = 0
    while index < len(text):
        char = text[index]
        if protected[index]:
            pieces.append(char)
            index += 1
            continue
        escaped = index > 0 and text[index - 1] == "\\"
        if char == "{" and not escaped:
            brace_depth += 1
        elif char == "}" and not escaped and brace_depth > 0:
            brace_depth -= 1
        if brace_depth == 0 and char in ("。", "；"):
            pieces.append(char)
            index += 1
            if index < len(text) and text[index] != "\n":
                pieces.append("\n")
                while index < len(text) and text[index] in " \t":
                    index += 1
            continue
        if (brace_depth == 0 and text.startswith("综上", index)
                and pieces and pieces[-1] != "\n"
                and not pieces[-1].endswith((" ", "\t"))):
            pieces.append("\n")
        pieces.append(char)
        index += 1
    out = "".join(pieces)
    out = re.sub(r"[ \t]+\n", "\n", out)
    out = re.sub(r"\n[ \t]+", "\n", out)
    out = re.sub(r"\n{3,}", "\n\n", out).strip()
    return {"text": out, "changed": out != text,
            "rules": ["solution_break"] if out != text else []}


# OCR 把行内公式定界符 $ 写错位的两类残渣：
#   · 闭合公式后多出一个孤零零的 `$;`（`…\dfrac{2}{m}$ $;` → `…\dfrac{2}{m}$;`）；
#   · 行首或子问标号/选项字母前漏了开定界符（`③ 0 < m < 2$ 时`、`；④ m = 2$ 时`、
#     `，C$ 正确` → `，$C$ 正确`）。
# 只在形状明确时动手，正常公式一字不改；幂等。
_STRAY_CLOSE_DOLLAR = re.compile(r"(?<!\$)\$[ \t　]*(?<!\$)\$(?=[;；,，.。、])")
# 字母列表被多包一个 $：OCR 把 `角 $A, B, C$` 写成 `角 $A, B, $C$`（三个 $），
# 导致后半个 $ 与下一段公式错配，整句公式错位、原样露出源码。只在逗号/顿号分隔的
# 纯大写字母列表上动手：`$A, B, $C$` / `$A,B,C, $D$` / `$E, F, G, $H$` → 合并成一个公式段。
_STRAY_LETTER_LIST_DOLLAR = re.compile(
    r"\$([A-Z](?:[ \t]*[,，、][ \t]*[A-Z])*)([ \t]*[,，、][ \t]*)\$([A-Z])\$")
_LINE_MISSING_OPEN = re.compile(r"^([ \t]*)([^一-鿿$\n]+)\$")
_CIRCLED_LABEL = "①-⑳"
_LABEL_MISSING_OPEN = re.compile(
    r"([;；,，、])[ \t]*(?:"
    r"([" + _CIRCLED_LABEL + r"])([^一-鿿$\n]*[^\s一-鿿$\n][^一-鿿$\n]*)\$"
    r"|([A-H])\$(?![A-Za-z0-9\\]))")
_MATHISH_PREFIX = re.compile(r"[=<>≤≥≠+\-−*/^_\\]")


def repair_stray_dollars(text: Any) -> str:
    r"""修补 OCR 错位的行内公式 ``$`` 定界符（幂等，纯函数）。"""
    if not isinstance(text, str) or "$" not in text:
        return text if isinstance(text, str) else ""
    out = _STRAY_LETTER_LIST_DOLLAR.sub(
        lambda m: "$" + m.group(1) + m.group(2) + m.group(3) + "$", text)
    out = _STRAY_CLOSE_DOLLAR.sub("$", out)
    lines: list[str] = []
    for line in out.split("\n"):
        match = _LINE_MISSING_OPEN.match(line)
        if match:
            prefix = match.group(2)
            circled = re.match(r"^[ \t]*([①-⑳])(.*)$", prefix)
            circled_tail = circled.group(2).strip() if circled else ""
            if (not re.search(r"[一-鿿]", prefix)
                    and (_MATHISH_PREFIX.search(prefix)
                         or (circled is not None and circled_tail))):
                lead = match.group(1)
                if circled is not None and circled_tail:
                    # 行首是 ①②③ 标签时，$ 要紧跟在标签后，不能把序号包进公式
                    #（「③ 0 < m < 2$」→「③ $0 < m < 2$」）；已有正常开定界
                    # 的「① $y=…」标签后没有公式正文，不会命中这里。
                    label_end = len(circled.group(1))
                    line = lead + line[len(lead):len(lead) + label_end] + " $" \
                        + line[len(lead) + label_end:].lstrip()
                else:
                    line = lead + "$" + line[len(lead):]
        lines.append(line)
    out = "\n".join(lines)

    def reopen_label(match: re.Match[str]) -> str:
        # 逗号分隔的字母列表 $A, B, C$ 里「, C$」不是漏开 $，而是公式段内的分隔符：
        # 该行匹配位置之前若有奇数个 $（正处于数学段内），原样保留，绝不插 $ 拆坏公式。
        line_start = out.rfind("\n", 0, match.start()) + 1
        if out.count("$", line_start, match.start()) % 2 == 1:
            return match.group(0)
        if match.group(2) is not None:
            content = match.group(3).strip()
            return "%s %s $%s$" % (match.group(1), match.group(2), content)
        return "%s $%s$" % (match.group(1), match.group(4))

    out = _LABEL_MISSING_OPEN.sub(reopen_label, out)
    return question_markup.repair_unmatched_dollars(out)


def normalize_question_notation(text: Any) -> dict[str, Any]:
    """统一版面记号清洗（幂等）：小问标号、作答位拆包、落单 ``$``、向量写法。

    返回 ``{text, changed, rules}``；题干/选项/解析/答案各字段共用同一份实现，
    识别回填与落库收口都在出口调用。
    """
    if not isinstance(text, str):
        return {"text": "", "changed": False, "rules": []}
    updated, rules = question_markup.normalize_markup(text)
    return {"text": updated, "changed": updated != text, "rules": rules}


def standardize_math_symbols(text: Any) -> str:
    """按唯一写法字典把数学段内的比较/等价记号收敛到标准命令写法。

    ``<``/``>`` → ``\\lt``/``\\gt``、``\\le``/``≤`` → ``\\leqslant``、
    ``\\ge``/``≥`` → ``\\geqslant``、``\\frac`` → ``\\dfrac``；段外正文一个字不动。
    幂等；字典库不可用时退回冻结静态表。
    """
    if not isinstance(text, str) or not text:
        return text if isinstance(text, str) else ""
    return latex_style_dict.clean_for_write(text)["text"]


def clean_recognized_text(text: Any, kind: Any = "", label: str = "") -> dict[str, Any]:
    """识别回填的统一出口：记号 → 折行 → 作答位，一次交代改了哪几类。

    返回 ``{text, changed, rules, warnings}``；``kind`` 留空时只做记号与折行。
    """
    if not isinstance(text, str):
        return {"text": "", "changed": False, "rules": [], "warnings": []}
    original = text
    rules: list[str] = []
    warnings: list[str] = []
    section = strip_section_heads(text)
    if section["changed"]:
        rules.append("section_head")
        text = section["text"]
    promoted = cfrac_norm.promote(text)
    if promoted != text:
        rules.append("cfrac")
        text = promoted
    dollars = repair_stray_dollars(text)
    if dollars != text:
        rules.append("dollar_delimiter")
        text = dollars
    families = notation_norm.normalize(text)
    if families != text:
        rules.append("notation")
        text = families
    symbols = normalize_math_symbols(text)
    text = symbols["text"]
    rules.extend(symbols["rules"])
    merged = merge_wrapped_lines(text, label)
    text = merged["text"]
    warnings.extend(merged["warnings"])
    if merged["changed"]:
        rules.append("line_wrap")
    if "解析" in str(label):
        broken = break_solution_sentences(text)
        text = broken["text"]
        rules.extend(broken["rules"])
    early = normalize_question_notation(text)
    text = early["text"]
    rules.extend(early["rules"])
    slot = clean_answer_slot(text, kind)
    text = slot["text"]
    rules.extend(slot["rules"])
    warnings.extend(slot["warnings"])
    marked = normalize_question_notation(text)
    text = marked["text"]
    rules.extend(marked["rules"])
    return {"text": text, "changed": text != original,
            "rules": list(dict.fromkeys(rules)),
            "warnings": list(dict.fromkeys(warnings))}
