"""查重判据唯一入口：归一/指纹（一）＋骨架/签名/置信度（二），外加解法追加。"""

from __future__ import annotations

from typing import Any

from jzo_plugin_sdk.dedupe_normalize import (  # noqa: F401
    CALIBRATED_TOTAL,
    COMMAND_MARK,
    DEFAULT_TIER,
    FRACTION_OPERATOR,
    GROUP_CLOSE,
    GROUP_OPEN,
    LEVEL_CEILING,
    LEVEL_FLOOR,
    LEVEL_LABELS,
    LEVEL_ORDER,
    MAX_FRACTION_DEPTH,
    SEGMENT_MARK,
    SIGNAL_LABELS,
    SIGNAL_WEIGHTS,
    SKELETON_LEVELS,
    SKELETON_PLACEHOLDER,
    TIER_LABELS,
    TIER_LEVELS,
    _compare_form,
    _grade_of,
    _json_list,
    _mark_of,
    extensions_to_object,
    fingerprint,
    image_uris,
    normalize_text,
    normalized_options,
)
from jzo_plugin_sdk.dedupe_ext import EXT_GRADE_KEY, EXT_IMAGES_KEY, extensions_to_object  # noqa: F401
from jzo_plugin_sdk.dedupe_signature import (  # noqa: F401
    _frac_groups,
    _math_runs,
    _scan_math,
    _scan_runs,
    _signal,
    _skeleton_prose,
    accepts,
    confidence,
    formula_signature,
    level_rank,
    normalize_tier,
    number_sequence,
    number_sequence_equal,
    skeleton,
    surface_text,
    text_similarity,
)

_CN_NUMERALS = "二三四五六七八九十"


def solution_label(ordinal: int) -> str:
    return f"解法{_CN_NUMERALS[ordinal - 1]}" if 1 <= ordinal <= len(_CN_NUMERALS) else f"解法{ordinal + 1}"


def append_solution(primary: str, copy: str, ordinal: int) -> str:
    """把副本解析并进保留项；保留项没有解析时，副本就是解法一。"""
    body = str(copy or "").strip()
    if not body:
        return primary
    if not primary.strip():
        return body
    return f"{primary.rstrip()}\n\n**{solution_label(ordinal)}**\n\n{body}"


__all__ = [name for name in dir() if not name.startswith("__")] + ["_compare_form", "_grade_of", "_json_list", "_mark_of"]
