from __future__ import annotations
import re
from typing import Any
_RANGE = re.compile(r"(?:^|[^\d])(\d{1,3})\s*[-–—~～至]\s*(\d{1,3})\s*[：:]?\s*([^\n]*)")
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
_STEM_HEAD = re.compile(r"^(?:已知|求|设|若|下列|函数|如图|对于|命题|记|已|在△|在\()")
_SECTION_WORD = re.compile(
    r"^(?:教学提示|命题人|点评|分析|点睛|考点|专题|方法|小结|注意|说明|评析|思路|答案|解析|详解)")
_ANSWER_WORD = re.compile(r"答\s*案|参\s*考\s*答\s*案|解\s*析|详\s*解")
_KEY_MARK = re.compile(r"(?:^|\n)\s*【?\s*(?:参\s*考\s*)?(?:答\s*案|解\s*析|详\s*解)\s*】?")
_SPECIAL = re.compile(r"^[（(]?\s*(?:略|略解|见解析|略见解析|无)\s*[)）]?[。.]?$")
_GARBLED = re.compile(r"[\ufffd\u25a1\u25a0]")
_LABEL_CUT = re.compile(
    r"(?:^|[\n。；;]|\s)(\d{1,3})\s*[.．、]\s*(?=【|解析|分析|详解|答案)")
_CLOSERS = (
    re.compile(r"故\s*答\s*案\s*[为是]\s*[：:]?\s*([^\n。；;]{1,60})"),
    re.compile(r"(?:综\s*上[^。\n]{0,20}?|因\s*此|所\s*以|故)\s*[，,：:]?\s*"
               r"答\s*案\s*[为是]\s*[：:]?\s*([^\n。；;]{1,60})"),
    re.compile(r"(?:故|应|综\s*上[^。\n]{0,20}?|因\s*此|所\s*以)\s*选\s*[：:]?\s*"
               r"([A-Ha-h]{1,4})(?:\s*[项题]?)(?![A-Za-z])"),
    re.compile(r"(?:综\s*上|因\s*此)\s*[：:，,]\s*([^\n。；;]{1,60})"), )
_TRAIL = " \t：:，,。；;、"
_CHOICE_ONLY = re.compile(r"^[A-Ha-h]{1,4}$")
def _numeric_label(label: Any) -> int | None:
    match = re.match(r"\s*(\d{1,3})", str(label or ""))
    return int(match.group(1)) if match else None
def _compare_form(value: Any) -> str:
    text = canonical(value).replace("$", "")
    for minus in ("\u2212", "\uff0d", "\u2010"):
        text = text.replace(minus, "-")
    return re.sub(r"\s+", "", text)
def canonical(value: Any) -> str:
    text = str(value or "").strip().strip(_TRAIL)
    if _CHOICE_ONLY.fullmatch(text):
        return "".join(sorted({char.upper() for char in text}))
    return text
def special_reason(value: Any) -> str:
    text = str(value or "")
    if _GARBLED.search(text):
        return "答案含缺字或方框，已留空待老师核"
    if _SPECIAL.fullmatch(text.strip()):
        return "答案写「略/见解析」，已留空待老师核"
    return ""
def _range_entries(text: str, label: int) -> tuple[list[str], str, bool]:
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
        if _SENTENCE_PUNCT.search(line) or len(line.strip()) > 120:
            continue
        found = list(_FILL_PAIR.finditer(line))
        if not found:
            continue
        values = [canonical(match.group(2)) for match in found]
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
    number = _numeric_label(label)
    if number is None:
        return text
    matches = [match for match in _LABEL_CUT.finditer(text or "")
               if int(match.group(1)) == number]
    return (text or "")[matches[-1].end():] if matches else (text or "")
def _closer_values(text: str) -> list[str]:
    values: list[str] = []
    tail = str(text or "")[-300:]
    for pattern in _CLOSERS:
        for match in pattern.finditer(tail):
            value = canonical(match.group(1))
            if value and len(value) <= 60 and not _ANSWER_WORD.search(value):
                values.append(value)
    return list(dict.fromkeys(values))
def from_solution(solution: str, label: Any = "") -> tuple[str, str]:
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
