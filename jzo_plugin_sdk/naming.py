from __future__ import annotations
import re
_ROUND_DIGITS = {
    "零": 0, "一": 1, "二": 2, "三": 3, "四": 4,
    "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10, }
MOCK_ROUND_RE = re.compile(r"([零一二三四五六七八九十\d]+)\s*模")
NO_SEMESTER_TYPES = frozenset({"竞赛", "自主招生", "强基计划", "模拟考", "模考", "高考"})
def parse_mock_round(text: object) -> int | None:
    match = MOCK_ROUND_RE.search(str(text or ""))
    if match is None:
        return None
    raw = match.group(1)
    if raw.isdigit():
        value = int(raw)
    elif raw == "十":
        value = 10
    elif raw.startswith("十"):
        value = 10 + _ROUND_DIGITS.get(raw[1:], 0)
    elif raw.endswith("十"):
        value = _ROUND_DIGITS.get(raw[0], 0) * 10
    else:
        value = _ROUND_DIGITS.get(raw, 0)
    return value if 1 <= value <= 10 else None
def semester_applies(exam_type: object) -> bool:
    name = str(exam_type or "").strip()
    return name not in NO_SEMESTER_TYPES and parse_mock_round(name) is None
__all__ = [
    "MOCK_ROUND_RE",
    "NO_SEMESTER_TYPES",
    "parse_mock_round",
    "semester_applies", ]
