"""试卷命名的**类型 × 字段矩阵**：只留「哪些类型有学期 / 轮次怎么认」两条规则。

2026-12-05 主公拍板：**卷名不再自动拼装**，由老师手定（默认原文件名，可改）。
本模块只保留结构化字段仍要用的规则——学期是否适用、月份推学期、模考轮次解析；
旧的拼装函数已整块下线，任何地方都不许再按元数据现拼卷名。
"""

from __future__ import annotations

import re

_ROUND_DIGITS = {
    "零": 0, "一": 1, "二": 2, "三": 3, "四": 4,
    "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10,
}
MOCK_ROUND_RE = re.compile(r"([零一二三四五六七八九十\d]+)\s*模")
# 类型 × 字段矩阵（主公 2026-12）：学期不适用的类型。模拟考一族另按轮次正则认。
NO_SEMESTER_TYPES = frozenset({"竞赛", "自主招生", "强基计划", "模拟考", "模考", "高考"})


def parse_mock_round(text: object) -> int | None:
    """从「一模 / 二模 / 2模」之类的文本里认出轮次；认不出返回 None。"""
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
    """这一类型有没有「学期」：竞赛/自招/强基/模拟考/高考没有，其余都有。

    模拟考一族（一模 / 2模）与「模考」同属模拟考，同样没有学期；
    字典外的类型（联考、开学考…）保持既有口径——有学期就拼。
    """
    name = str(exam_type or "").strip()
    return name not in NO_SEMESTER_TYPES and parse_mock_round(name) is None


__all__ = [
    "MOCK_ROUND_RE",
    "NO_SEMESTER_TYPES",
    "parse_mock_round",
    "semester_applies",
]
