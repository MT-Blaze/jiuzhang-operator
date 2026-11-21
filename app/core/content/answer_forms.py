"""答案四形态与解析收口句：纯函数，只读文本，不出网、不猜。

四种写法（2026-11-02 主公样例与判据 22 的原话）：

- 速查表：``1-12 AC BCD…`` 按题号取字母串；
- 紧凑行：``1.A2.B3.D`` 或 ``13.充要条件 14.-1`` 按题号切分；
- 摘要行：``17. (1)…；(2)…`` 整条摘要就是答案；
- ``略``/乱码：留空并标待核，绝不拿「略」当答案。

再加判据 31：解析在、答案空时，只从收口句
（故答案为／故选／综上／因此）摘答案；摘不出或互相矛盾就留空。

认不出不猜：所有函数在拿不准时返回空串与 ``review`` 原因，由调用方
把「待老师核」显性化。
"""

from __future__ import annotations

import re
from typing import Any

_RANGE = re.compile(r"(?:^|[^\d])(\d{1,3})\s*[-–—~～至]\s*(\d{1,3})\s*[：:]?\s*([^\n]*)")
# 速查表必须整行就是「题号区间 + 字母串」，题干里的「Sn+1- 2Sn」不算。
_RANGE_LINE = re.compile(
    r"^\s*(\d{1,3})\s*[-–—~～至]\s*(\d{1,3})\s*[：:]?\s*([^\n]*)$")
_SENTENCE_PUNCT = re.compile(r"[，。；;？?！!]")
_DECIMAL_PAIR = re.compile(r"^\d{1,3}\.\d+$")
_CHOICE_PAIR = re.compile(r"(\d{1,3})\s*[.．、:：]\s*([A-Ha-h]{1,4})(?![A-Za-z])")
_FILL_PAIR = re.compile(
    r"(?:^|[\s])(\d{1,3})\s*[.．、:：]\s*(.+?)(?=(?:\s{1,}\d{1,3}\s*[.．、:：])|$)",
    re.S)
_LABEL_LINE = re.compile(r"^\s*(\d{1,3})\s*[.．、:：]\s*(.+)$", re.S)
_SUBPART = re.compile(r"[（(]\s*\d\s*[)）]")
_QUESTION_HEAD = re.compile(
    r"^[（(]\s*\d\s*[)）]\s*(?:求|已知|设|若|讨论|计算|判断|写出|解：)")
# 题干行也长「12. 已知函数…」的样子；答案紧排行必须把这种行排掉。
_STEM_HEAD = re.compile(r"^(?:已知|求|设|若|下列|函数|如图|对于|命题|记|已|在△|在\()")
# 答案页常夹排版小标题（「14. 教学提示」），不是第 14 题的答案。
_SECTION_WORD = re.compile(
    r"^(?:教学提示|命题人|点评|分析|点睛|考点|专题|方法|小结|注意|说明|评析|思路|答案|解析|详解)")
_ANSWER_WORD = re.compile(r"答\s*案|参\s*考\s*答\s*案|解\s*析|详\s*解")
# 行首才是答案区标记；「下列说法正确的是」里的「答案」不算。
_KEY_MARK = re.compile(r"(?:^|\n)\s*【?\s*(?:参\s*考\s*)?(?:答\s*案|解\s*析|详\s*解)\s*】?")
_SPECIAL = re.compile(r"^[（(]?\s*(?:略|略解|见解析|略见解析|无)\s*[)）]?[。.]?$")
_GARBLED = re.compile(r"[\ufffd\u25a1\u25a0]")
# 题块尾巴常是「故选：B. 4.【详解】…」：题号前可能只有空格，不一定是行首。
_LABEL_CUT = re.compile(
    r"(?:^|[\n。；;]|\s)(\d{1,3})\s*[.．、]\s*(?=【|解析|分析|详解|答案)")

_CLOSERS = (
    re.compile(r"故\s*答\s*案\s*[为是]\s*[：:]?\s*([^\n。；;]{1,60})"),
    re.compile(r"(?:综\s*上[^。\n]{0,20}?|因\s*此|所\s*以|故)\s*[，,：:]?\s*"
               r"答\s*案\s*[为是]\s*[：:]?\s*([^\n。；;]{1,60})"),
    re.compile(r"(?:故|应|综\s*上[^。\n]{0,20}?|因\s*此|所\s*以)\s*选\s*[：:]?\s*"
               r"([A-Ha-h]{1,4})(?:\s*[项题]?)(?![A-Za-z])"),
    # 「综上：x=1」「因此，m=2」这类结论句：只认带冒号/逗号的紧接写法。
    re.compile(r"(?:综\s*上|因\s*此)\s*[：:，,]\s*([^\n。；;]{1,60})"),
)
_TRAIL = " \t：:，,。；;、"
_CHOICE_ONLY = re.compile(r"^[A-Ha-h]{1,4}$")


def _numeric_label(label: Any) -> int | None:
    match = re.match(r"\s*(\d{1,3})", str(label or ""))
    return int(match.group(1)) if match else None


def _compare_form(value: Any) -> str:
    """对账用：去掉空白与数学包裹，减号各种写法统一成 ``-``。"""
    text = canonical(value).replace("$", "")
    for minus in ("\u2212", "\uff0d", "\u2010"):
        text = text.replace(minus, "-")
    return re.sub(r"\s+", "", text)


def canonical(value: Any) -> str:
    """答案原文归一：去包装标点；纯字母串按字母序去重（多选口径）。"""
    text = str(value or "").strip().strip(_TRAIL)
    if _CHOICE_ONLY.fullmatch(text):
        return "".join(sorted({char.upper() for char in text}))
    return text


def special_reason(value: Any) -> str:
    """「略」/乱码这类答案不是答案：返回待核原因，正常答案返回空。"""
    text = str(value or "")
    if _GARBLED.search(text):
        return "答案含缺字或方框，已留空待老师核"
    if _SPECIAL.fullmatch(text.strip()):
        return "答案写「略/见解析」，已留空待老师核"
    return ""


def _range_entries(text: str, label: int) -> tuple[list[str], str, bool]:
    """速查表：整行「题号区间 + 字母串」。

    返回 (该题号上的候选, 待核原因, 是否认出速查表行)。题干里零散的
    ``Sn+1- 2Sn`` 不算速查表，避免把普通题当答案区。
    """
    values: list[str] = []
    review = ""
    hit = False
    for line in str(text or "").split("\n"):
        if _SENTENCE_PUNCT.search(line):
            continue
        match = _RANGE_LINE.match(line)
        if not match:
            continue
        hit = True
        start, end = int(match.group(1)), int(match.group(2))
        if end < start:
            start, end = end, start
        if not (start <= label <= end):
            continue
        # 同一行常接着下一段速查表（``1-5 ACDBA 6-10 BCADA``）：先切掉，
        # 别把后面一段的字母算进本段。
        tail = re.split(r"\d{1,3}\s*[-–—~～至]\s*\d{1,3}", match.group(3) or "")[0]
        tokens = re.findall(r"[A-Ha-h]{1,4}", tail)
        count = end - start + 1
        letters = "".join(token.upper() for token in tokens)
        if not tokens or not letters:
            review = review or "答案速查表第 %d–%d 题这一段没有字母" % (start, end)
            continue
        if len(tokens) == count:
            picked = tokens[label - start]
        elif len(letters) == count:
            picked = letters[label - start]
        else:
            review = review or ("答案速查表第 %d–%d 题写了 %d 个字母，"
                                "对不上 %d 道题" % (start, end, len(letters), count))
            continue
        values.append(canonical(picked))
    return values, review, hit


def _choice_pairs(text: str) -> tuple[dict[int, str], str]:
    pairs: dict[int, str] = {}
    review = ""
    for match in _CHOICE_PAIR.finditer(text or ""):
        number, value = int(match.group(1)), canonical(match.group(2))
        if number in pairs and pairs[number] != value:
            review = "答案速查表第 %d 题出现两种写法（%s / %s）" % (
                number, pairs[number], value)
            continue
        pairs[number] = value
    return pairs, review


def _fill_pairs(text: str) -> tuple[dict[int, str], str]:
    pairs: dict[int, str] = {}
    review = ""
    for line in str(text or "").split("\n"):
        # 带句读的整行是题干/解答；紧凑答案行一般没有逗号句号问号。
        if _SENTENCE_PUNCT.search(line) or len(line.strip()) > 120:
            continue
        found = list(_FILL_PAIR.finditer(line))
        if not found:
            continue
        values = [canonical(match.group(2)) for match in found]
        # 全是「4.1 3.9 3.8」这种小数表格行：题号与小数点分不开，宁可不认。
        if all(_DECIMAL_PAIR.match(match.group(0).strip()) for match in found):
            continue
        numeric = [value for value in values if re.match(r"^[-+]?\d", value or "")]
        if len(found) >= 3 and len(numeric) == len(values):
            continue
        for match, value in zip(found, values):
            number = int(match.group(1))
            if (not value or len(value) > 40 or re.search(r"\s", value)
                    or _STEM_HEAD.match(value) or _SECTION_WORD.match(value)
                    or value.startswith("【")):
                continue
            if number in pairs and pairs[number] != value:
                review = "紧凑答案第 %d 题出现两种写法（%s / %s）" % (
                    number, pairs[number], value)
                continue
            pairs[number] = value
    return pairs, review


def _summary_line(text: str, label: int) -> str:
    for match in _LABEL_LINE.finditer(text or ""):
        if int(match.group(1)) != label:
            continue
        value = canonical(match.group(2))
        if not value:
            continue
        return value
    return ""


def _standalone_summary(raw: str, label: int) -> tuple[str, str]:
    """没有速查表上下文时，只认形状很硬的单行摘要：17. (1)…；(2)…。

    条件刻意收紧：含两个以上小问标号、有分号、无问号、首个小问不是提问动词。
    仍标「请核对」，宁可让老师多看一眼，也不把题干当答案。
    """
    match = _LABEL_LINE.match(str(raw or "").strip())
    if not match or int(match.group(1)) != label:
        return "", ""
    value = canonical(match.group(2))
    if (not value or len(value) > 300 or value.count("\n") > 1
            or len(_SUBPART.findall(value)) < 2
            or not re.search(r"[；;]", value) or re.search(r"[？?]", value)
            or _QUESTION_HEAD.match(value)):
        return "", ""
    return value, "按答案摘要行识别，请老师核对"


def extract_key(text: str, raw: str, label: Any) -> tuple[str, str, bool]:
    """答案区文字 → (答案, 待核原因, 是否认出答案区)。

    速查表/紧凑行/摘要行三种写法都在这里；``label`` 是题块原题号。
    认不出答案区时返回 ``(空, 空, False)``，交给显式标记与收口句那条路。
    """
    number = _numeric_label(label)
    if number is None:
        return "", "", False
    label_line = _LABEL_LINE.match(str(raw or text or "").strip())
    if label_line and int(label_line.group(1)) == number:
        reason = special_reason(label_line.group(2))
        if reason:
            return "", reason, True
    body = str(text or "")
    pairs, choice_review = _choice_pairs(body)
    ranges, range_review, range_hit = _range_entries(body, number)
    fill_pairs, fill_review = _fill_pairs(body)
    # 单条「题号. 内容」既可能是答案，也可能是题干本身：没有答案区特征时
    # 一律不当答案，只认多题连排/整行速查表。
    recognized = (range_hit or len(pairs) >= 2 or len(fill_pairs) >= 2)
    if not recognized:
        raw_value, raw_review = _standalone_summary(raw or text, number)
        if raw_value:
            return raw_value, raw_review, True
        return "", "", False
    candidates = ranges + ([pairs[number]] if number in pairs else [])
    if number in fill_pairs:
        candidates.append(fill_pairs[number])
    if not candidates and str(raw or "") != body:
        # parse_scan_text 会先剥掉题块行首的「12.」，答案页首行「12. 1」就断了；
        # 原文还在，按原题号补找一次，别把已读到的答案标成「没找到」。
        raw_fill, _ = _fill_pairs(str(raw or ""))
        raw_choice, _ = _choice_pairs(str(raw or ""))
        candidates.extend(item for item in (raw_fill.get(number), raw_choice.get(number))
                          if item)
    if not candidates:
        summary = _summary_line(body, number)
        if summary:
            candidates.append(summary)
    review = range_review or choice_review or fill_review
    distinct = list(dict.fromkeys(item for item in candidates if item))
    if len(distinct) > 1:
        return "", (review or "答案区对第 %d 题给出两种写法（%s），已留空待核"
                    % (number, " / ".join(distinct[:3]))), True
    if distinct:
        value = distinct[0]
        reason = special_reason(value)
        return ("" if reason else value), (reason or ""), True
    return "", (review or "答案区里没找到第 %d 题" % number), True


def _slice_from_label(text: str, label: Any) -> str:
    """题块常粘着上一题的尾巴；按本块题号标记切到本题解析，避免串答案。"""
    number = _numeric_label(label)
    if number is None:
        return text
    matches = [match for match in _LABEL_CUT.finditer(text or "")
               if int(match.group(1)) == number]
    return (text or "")[matches[-1].end():] if matches else (text or "")


def _closer_values(text: str) -> list[str]:
    values: list[str] = []
    # 只认末段收口：解法中段的「因此 …」是推导，不是最终答案。
    tail = str(text or "")[-300:]
    for pattern in _CLOSERS:
        for match in pattern.finditer(tail):
            value = canonical(match.group(1))
            if value and len(value) <= 60 and not _ANSWER_WORD.search(value):
                values.append(value)
    return list(dict.fromkeys(values))


def from_solution(solution: str, label: Any = "") -> tuple[str, str]:
    """解析非空、答案空时，从收口句摘答案；无收口句或互相矛盾就留空。"""
    text = str(solution or "")
    if not text.strip():
        return "", ""
    reason = special_reason(text.strip())
    if reason and len(text.strip()) <= 20:
        return "", "解析写「略/见解析」，答案已留空待老师核"
    values = _closer_values(_slice_from_label(text, label))
    if not values:
        return "", ""
    if len(values) > 1:
        return "", "解析收口句有 %d 种答案（%s），已留空待核" % (
            len(values), " / ".join(values[:3]))
    value = values[0]
    reason = special_reason(value)
    return ("" if reason else value), (reason or "")


def answer_value(answer: Any, solution: str, label: Any) -> tuple[str, str]:
    """显式【答案】与解析收口句对账：答案有就以答案为准，矛盾只标待核。"""
    value = canonical(answer)
    reason = special_reason(value)
    if reason:
        return "", reason
    closer, closer_reason = from_solution(solution, label)
    if value and closer and _compare_form(value) != _compare_form(closer):
        return value, "答案与解析收口句不一致（%s / %s），请老师核" % (value, closer)
    if value:
        return value, ""
    return closer, closer_reason


__all__ = ["answer_value", "canonical", "extract_key", "from_solution",
           "special_reason"]
