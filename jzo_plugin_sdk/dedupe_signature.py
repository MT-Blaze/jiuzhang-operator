from __future__ import annotations
import difflib
import re
import unicodedata
from typing import Any
from app.core.content import latex_style_dict
from jzo_plugin_sdk.dedupe_normalize import (
    COMMAND_MARK, FRACTION_OPERATOR, GROUP_CLOSE, GROUP_OPEN, MAX_FRACTION_DEPTH,
    LEVEL_CEILING, LEVEL_FLOOR, LEVEL_LABELS, LEVEL_ORDER, SKELETON_LEVELS,
    SIGNAL_LABELS, SIGNAL_WEIGHTS, CALIBRATED_TOTAL, SEGMENT_MARK,
    SKELETON_PLACEHOLDER, TIER_LABELS, TIER_LEVELS, DEFAULT_TIER,
    _BARE_NUMBER, _SIGN_DROP, _SIGN_DROP_CONTROLS, _SIGN_TEXT_COMMANDS,
    _SIGN_TRANSPARENT, _compare_form, _json_list, normalize_text, )
def text_similarity(left: str, right: str) -> float:
    if not left or not right:
        return 0.0
    if left == right:
        return 1.0
    shorter, longer = sorted((len(left), len(right)))
    if not longer or shorter / longer < 0.5:
        return 0.0
    return difflib.SequenceMatcher(None, left, right).ratio()
def surface_text(stem: Any, options_raw: Any = None) -> str:
    parts = [str(stem or "")]
    for item in _json_list(options_raw):
        body = item.get("content") if isinstance(item, dict) else item
        parts.append(str(body or ""))
    return "\n".join(part for part in parts if part)
def skeleton(value: Any) -> str:
    text = _compare_form(value)
    if not text:
        return ""
    pieces: list[str] = []
    cursor = 0
    for start, end, _unclosed in latex_style_dict.math_spans(text):
        pieces.append(_skeleton_prose(text[cursor:start]))
        pieces.append(SKELETON_PLACEHOLDER)
        cursor = end
    pieces.append(_skeleton_prose(text[cursor:]))
    return "".join(pieces)
def _skeleton_prose(segment: str) -> str:
    if not segment:
        return ""
    segment = unicodedata.normalize("NFKC", segment)
    segment = "".join(char for char in segment if not char.isspace())
    kept: list[str] = []
    for char in segment:
        if char.isascii() or char.isspace():
            continue
        if unicodedata.category(char)[0] in ("P", "S", "N"):
            continue
        kept.append(char)
    return "".join(kept)
def _math_runs(text: str) -> list[str]:
    pieces: list[str] = []
    cursor = 0
    for start, end, _unclosed in latex_style_dict.math_spans(text):
        if start > cursor:
            pieces.append(SEGMENT_MARK)
        pieces.append(text[start:end])
        cursor = end
    return [piece for piece in "".join(pieces).split(SEGMENT_MARK) if piece]
def _scan_runs(value: Any) -> tuple[list[str], list[str]]:
    tokens: list[str] = []
    numbers: list[str] = []
    text = _compare_form(value)
    cursor = 0
    tail = (len(text), len(text), False)
    for start, end, _unclosed in [*latex_style_dict.math_spans(text), tail]:
        found = _BARE_NUMBER.findall(text[cursor:start])
        tokens.extend(found)
        numbers.extend(found)
        _scan_math(text[start:end], tokens, numbers)
        cursor = end
    return tokens, numbers
def formula_signature(value: Any) -> str:
    return " ".join(_scan_runs(value)[0])
def number_sequence(value: Any) -> list[str]:
    return _scan_runs(value)[1]
def _scan_math(segment: str, tokens: list[str], numbers: list[str], depth: int = 0) -> None:
    i = 0
    n = len(segment)
    while i < n:
        char = segment[i]
        if char == "$" or char in _SIGN_DROP:
            i += 1
            continue
        if char == "\\":
            name, tail = latex_style_dict.read_command(segment, i)
            if name is None:
                control = segment[i + 1:tail]
                if control not in _SIGN_DROP_CONTROLS:
                    tokens.append(COMMAND_MARK + control)
                i = tail
                continue
            if name in ("frac", "dfrac"):
                groups, end = (_frac_groups(segment, tail)
                               if depth < MAX_FRACTION_DEPTH else (None, tail))
                if groups is not None:
                    for index, inner in enumerate(groups):
                        if index:
                            tokens.append(FRACTION_OPERATOR)
                        inner_tokens: list[str] = []
                        _scan_math(inner, inner_tokens, numbers, depth + 1)
                        if len(inner_tokens) > 1:
                            tokens.extend([GROUP_OPEN, *inner_tokens, GROUP_CLOSE])
                        else:
                            tokens.extend(inner_tokens)
                    i = end
                    continue
                tokens.append(COMMAND_MARK + name)
                i = tail
                continue
                tokens.append(COMMAND_MARK + name)
                i = tail
                continue
            if name in _SIGN_TRANSPARENT:
                if name in _SIGN_TEXT_COMMANDS and tail < n and segment[tail] == "{":
                    end = latex_style_dict.match_group(segment, tail)
                    tokens.extend(_skeleton_prose(segment[tail + 1:end - 1]))
                    i = end
                    continue
                i = tail
                continue
            tokens.append(COMMAND_MARK + name)
            i = tail
            continue
        if char.isdigit():
            j = i
            while j < n and (segment[j].isdigit()
                             or (segment[j] == "." and j + 1 < n and segment[j + 1].isdigit())):
                j += 1
            number = segment[i:j]
            numbers.append(number)
            tokens.append(number)
            i = j
            continue
        if char.isascii() and char.isalpha():
            tokens.append(char)
            i += 1
            continue
        if not char.isascii():
            tokens.append(char)
            i += 1
            continue
        tokens.append(char)
        i += 1
def _frac_groups(segment: str, start: int) -> tuple[list[str] | None, int]:
    groups: list[str] = []
    i = start
    n = len(segment)
    for _ in range(2):
        while i < n and segment[i] == " ":
            i += 1
        if i >= n or segment[i] != "{":
            return None, start
        end = latex_style_dict.match_group(segment, i)
        if end >= n and segment[end - 1] != "}":
            return None, start
        groups.append(segment[i + 1:end - 1])
        i = end
    return groups, i
def confidence(left: Any, right: Any, *, mark_equal: bool = False,
               answer_state: "bool | None" = None) -> dict[str, Any]:
    skeleton_left, skeleton_right = skeleton(left), skeleton(right)
    ratio = text_similarity(skeleton_left, skeleton_right)
    signature_left, signature_right = formula_signature(left), formula_signature(right)
    numbers_left, numbers_right = number_sequence(left), number_sequence(right)
    signature_equal = bool(signature_left or signature_right) and signature_left == signature_right
    numbers_equal = number_sequence_equal(numbers_left, numbers_right)
    if mark_equal:
        level = "certain"
    elif signature_equal and ratio >= SKELETON_LEVELS["very_similar"]:
        level = "very_similar"
    elif ratio >= SKELETON_LEVELS["fairly_similar"]:
        level = "fairly_similar"
    elif ratio >= SKELETON_LEVELS["possible"]:
        level = "possible"
    else:
        level = ""
    raw = 0.0
    if signature_equal:
        raw += SIGNAL_WEIGHTS["signature"]
    raw += SIGNAL_WEIGHTS["skeleton"] * ratio
    if numbers_equal:
        raw += SIGNAL_WEIGHTS["numbers"]
    if answer_state is True:
        raw += SIGNAL_WEIGHTS["answer"]
    if level == "certain":
        percent = LEVEL_CEILING["certain"]
    elif level:
        floor, ceiling = LEVEL_FLOOR[level], LEVEL_CEILING[level]
        span = ceiling - floor
        scaled = 100.0 * raw / CALIBRATED_TOTAL
        percent = floor + min(span, round(span * scaled / 100.0))
    else:
        percent = 0
    signals = [
        _signal("mark", mark_equal, "指纹全等" if mark_equal else "指纹不等"),
        _signal("signature", signature_equal,
                "签名全等" if signature_equal else f"签名差异：{signature_left[:60]} ↔ {signature_right[:60]}"),
        _signal("skeleton", ratio >= SKELETON_LEVELS["possible"], f"骨架相似度 {round(ratio * 100)}%"),
        _signal("numbers", numbers_equal,
                "数字序列一致" if numbers_equal else f"数字差异：{' '.join(numbers_left[:12])} ↔ {' '.join(numbers_right[:12])}"), ]
    if answer_state is None:
        signals.append(_signal("answer", False, "有一边没写答案，无法比较"))
    else:
        signals.append(_signal("answer", answer_state,
                               "答案一致" if answer_state else "答案明确不同"))
    return {
        "level": level,
        "label": LEVEL_LABELS.get(level, ""),
        "percent": percent,
        "similarity": round(ratio, 4),
        "signature_equal": signature_equal,
        "numbers_equal": numbers_equal,
        "mark_equal": bool(mark_equal),
        "answer_state": answer_state,
        "signals": signals,
        "note": "档位只表示写法像不像，不表示是不是同一道题；最终由老师肉眼定。", }
def _signal(key: str, hit: bool, detail: str) -> dict[str, Any]:
    return {"key": key, "label": SIGNAL_LABELS[key], "hit": bool(hit),
            "weight": SIGNAL_WEIGHTS[key], "detail": detail}
def number_sequence_equal(left: list[str], right: list[str]) -> bool:
    if not left and not right:
        return False
    return list(left) == list(right)
def level_rank(level: str) -> int:
    return LEVEL_ORDER.index(level) if level in LEVEL_ORDER else len(LEVEL_ORDER)
def accepts(level: str, tier: Any = None) -> bool:
    key = str(tier or DEFAULT_TIER)
    return level in TIER_LEVELS.get(key, TIER_LEVELS[DEFAULT_TIER])
def normalize_tier(tier: Any) -> str:
    key = str(tier or "").strip().lower()
    return key if key in TIER_LEVELS else DEFAULT_TIER
