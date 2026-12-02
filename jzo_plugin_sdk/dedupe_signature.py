"""查重判据纯函数层（二）：正文骨架、公式签名与置信度档位。"""

from __future__ import annotations

import difflib
import re
import unicodedata
from typing import Any

from app.core.content import latex_style_dict
from jzo_plugin_sdk.dedupe_ext import extension_entry, extensions_to_object
from jzo_plugin_sdk.dedupe_normalize import (
    COMMAND_MARK, FRACTION_OPERATOR, GROUP_CLOSE, GROUP_OPEN, MAX_FRACTION_DEPTH,
    LEVEL_CEILING, LEVEL_FLOOR, LEVEL_LABELS, LEVEL_ORDER, SKELETON_LEVELS,
    SIGNAL_LABELS, SIGNAL_WEIGHTS, CALIBRATED_TOTAL, SEGMENT_MARK,
    SKELETON_PLACEHOLDER, TIER_LABELS, TIER_LEVELS, DEFAULT_TIER,
    _BARE_NUMBER, _SIGN_DROP, _SIGN_DROP_CONTROLS, _SIGN_TEXT_COMMANDS,
    _SIGN_TRANSPARENT, _compare_form, _json_list, normalize_text,
)

def text_similarity(left: str, right: str) -> float:
    """两段归一文本的相似比（0~1）；长度差一倍以上直接归零，省下一次逐字比对。"""
    if not left or not right:
        return 0.0
    if left == right:
        return 1.0
    shorter, longer = sorted((len(left), len(right)))
    if not longer or shorter / longer < 0.5:
        return 0.0
    return difflib.SequenceMatcher(None, left, right).ratio()


def surface_text(stem: Any, options_raw: Any = None) -> str:
    """题面文本（题干 ‖ 选项正文）：骨架与签名都算在这个上面，不含答案与解析。"""
    parts = [str(stem or "")]
    for item in _json_list(options_raw):
        body = item.get("content") if isinstance(item, dict) else item
        parts.append(str(body or ""))
    return "\n".join(part for part in parts if part)


def skeleton(value: Any) -> str:
    """正文骨架：数学段换成一个占位符，段外只留中文与标点（骨架只负责召回）。"""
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
    """非数学段：**只留汉字与字母**——标点（中英文一视同仁）、数字、符号全丢。

    台账第 51 条写的是「只留中文与标点」，落地时按「只留汉字与字母」执行，理由两条：

    ① NFKC 会把全角标点折成 ASCII（「，」→「,」、「（）」→「()」、「１」→「1」），
      「先删中文标点」那条规矩拦不住手打英文逗号的老师，两套归一各走各路；
    ② 标点是誊抄噪声里最多的那一类，而骨架只负责**按中文表述召回**，区分度全在
      公式签名那一层——让「a<b」和「a>b」长出两个骨架是帮倒忙。
    「（个）」这种括注里的**汉字**照留（「个」是量词，不是噪声），只有括号本身消失。

    顺序：NFKC（全角折半角）→ 删空白（NFKC 把 U+3000 折成半角空格，必须在这之后）
    → 丢 ASCII → 按 Unicode 类别丢掉仍在非 ASCII 区的标点/符号/数字（○、√、±、２ 这些）。
    """
    if not segment:
        return ""
    segment = unicodedata.normalize("NFKC", segment)
    segment = "".join(char for char in segment if not char.isspace())
    kept: list[str] = []
    for char in segment:
        if char.isascii() or char.isspace():
            continue
        # ○（So，几何里表示圆）、√（So）、±（Sm）这类符号不算正文；NFKC 后仍留在
        # 非 ASCII 区的标点/符号（如「、」以外的少数）在这里按 Unicode 类别兜一道。
        if unicodedata.category(char)[0] in ("P", "S", "N"):
            continue
        kept.append(char)
    return "".join(kept)


def _math_runs(text: str) -> list[str]:
    """把**相邻的**数学段并成一段：``$a$$b$`` 与 ``$ab$`` 写的是一回事，不分边界。

    外部仍经 ``dedupe`` re-export 取用；签名扫描现按原顺序同扫正文裸数字。段与段
    之间只有正文时留 ``SEGMENT_MARK``——否则 ``$a$ 且 $b$`` 与 ``$ab$`` 会长出同一个签名。
    """
    pieces: list[str] = []
    cursor = 0
    for start, end, _unclosed in latex_style_dict.math_spans(text):
        if start > cursor:
            pieces.append(SEGMENT_MARK)
        pieces.append(text[start:end])
        cursor = end
    return [piece for piece in "".join(pieces).split(SEGMENT_MARK) if piece]


def _scan_runs(value: Any) -> tuple[list[str], list[str]]:
    """一个题面 → ``(签名 token 序列, 数字序列)``；第 57 条起数学段与正文裸数字同扫。"""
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
    """公式签名：数学段＋正文裸数字（正文汉字归骨架），按顺序的空格分隔 token 串。"""
    return " ".join(_scan_runs(value)[0])


def number_sequence(value: Any) -> list[str]:
    """数学段里按顺序出现的数字（含小数），用来出「数字是否一致」这个确定信号。"""
    return _scan_runs(value)[1]

def _scan_math(segment: str, tokens: list[str], numbers: list[str], depth: int = 0) -> None:
    """把一个数学段拆成签名 token；``tokens``/``numbers`` 由调用方提供，按顺序追加。

    ``depth`` 是 ``\\frac`` 的嵌套层数：每往分子/分母里钻一层就 +1，超过
    ``MAX_FRACTION_DEPTH`` 直接按「读不动」处理（命令名进签名，不猜）。
    """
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
            # 写法字典已把 frac/tfrac 收敛成 dfrac（2026-12-02 主公统一大号），两种都要按分数摊平。
            if name in ("frac", "dfrac"):
                groups, end = (_frac_groups(segment, tail)
                               if depth < MAX_FRACTION_DEPTH else (None, tail))
                if groups is not None:
                    for index, inner in enumerate(groups):
                        if index:
                            tokens.append(FRACTION_OPERATOR)
                        # 分子/分母**整串**先扫成一个子签名，多于一个 token 时用括号
                        # 包住：\frac{a+b}{2} → ( a + b ) / 2，既和 (a+b)/2 撞上，
                        # 又和 a + b / 2 分开——摊平会丢结合关系，那是误报的源头。
                        inner_tokens: list[str] = []
                        _scan_math(inner, inner_tokens, numbers, depth + 1)
                        if len(inner_tokens) > 1:
                            tokens.extend([GROUP_OPEN, *inner_tokens, GROUP_CLOSE])
                        else:
                            tokens.extend(inner_tokens)
                    i = end
                    continue
                # 参数不是花括号形（写法字典没认下来的怪写法）：命令名进签名，不猜
                tokens.append(COMMAND_MARK + name)
                i = tail
                continue
                # 参数不是花括号形（写法字典没认下来的怪写法）：命令名进签名，不猜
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
    """读 ``\\frac`` 的两个花括号参数；读不齐就回 ``(None, start)``，绝不猜。"""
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
    """两个题面之间的可解释置信度（判据 2.5）：档位＋百分比＋逐条信号明细。

    ``left``/``right`` 传**原始题面文本**（骨架与签名自己会先过比对归一）；
    ``answer_state`` 是 ``True``/``False``/``None``（``None``＝有一边没表态，
    只登记信号，绝不当成「答案不同」）。
    """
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
                "数字序列一致" if numbers_equal else f"数字差异：{' '.join(numbers_left[:12])} ↔ {' '.join(numbers_right[:12])}"),
    ]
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
        "note": "档位只表示写法像不像，不表示是不是同一道题；最终由老师肉眼定。",
    }


def _signal(key: str, hit: bool, detail: str) -> dict[str, Any]:
    return {"key": key, "label": SIGNAL_LABELS[key], "hit": bool(hit),
            "weight": SIGNAL_WEIGHTS[key], "detail": detail}


def number_sequence_equal(left: list[str], right: list[str]) -> bool:
    """数字序列是否一致；两边都没有数字时算「无法比较」，不给这一票。"""
    if not left and not right:
        return False
    return list(left) == list(right)


def level_rank(level: str) -> int:
    """档位排序键：越像越靠前；空档（没达门槛）排最后。"""
    return LEVEL_ORDER.index(level) if level in LEVEL_ORDER else len(LEVEL_ORDER)


def accepts(level: str, tier: Any = None) -> bool:
    """这一档在给定门槛下进不进池；不认识的门限一律按默认最宽档处理。"""
    key = str(tier or DEFAULT_TIER)
    return level in TIER_LEVELS.get(key, TIER_LEVELS[DEFAULT_TIER])


def normalize_tier(tier: Any) -> str:
    """把外面递进来的档位名收进三档之一；不认识的落默认最宽档，不自造第四档。

    门槛只认这张表里的键（``strict`` / ``standard`` / ``loose``）：API 层、池子层
    各自「猜一个档」就是第二套尺子，判据 2.6 不允许。
    """
    key = str(tier or "").strip().lower()
    return key if key in TIER_LEVELS else DEFAULT_TIER


# ------------------------------------------------------------------ 组内差异

def _topic_ids_from(con: Any, question_ids: Iterable[str]) -> dict[str, list[str]]:
    result: dict[str, list[str]] = {}
    ids = list(question_ids)
    if not ids:
        return result
    for row in con.execute(
        f"SELECT question_id, topic_id FROM question_topics"
        f" WHERE question_id IN ({', '.join('?' for _ in ids)}) ORDER BY question_id, topic_id", ids
    ):
        result.setdefault(row["question_id"], []).append(str(row["topic_id"]))
    return {key: sorted(value) for key, value in result.items()}


def _source_keys_from(con: Any, question_ids: Iterable[str]) -> dict[str, list[str]]:
    result: dict[str, list[str]] = {}
    ids = list(question_ids)
    if not ids:
        return result
    for row in con.execute(
        f"SELECT qs.question_id AS qid, qs.source_id, qs.question_no FROM question_sources qs"
        f" WHERE qs.question_id IN ({', '.join('?' for _ in ids)}) ORDER BY qs.id", ids
    ):
        result.setdefault(row["qid"], []).append(f"{row['source_id']}#{row['question_no']}")
    return {key: sorted(value) for key, value in result.items()}


def _grade_of(row: Any) -> str:
    entry = extension_entry(row["extensions"], "grade")
    return normalize_text(entry.get("grade")) if entry else ""


def _diff_fields(row: Any, fields: dict[str, str], mounts: dict[str, list[str]],
                 links: dict[str, list[str]]) -> None:
    """把一行的各维度取值塞进 ``fields``；同一维度出现两种取值，出参就点亮这个字段。"""
    values = {
        "answer": normalize_text(row["answer"]),
        "solution": normalize_text(row["solution"]),
        "difficulty": str(row["difficulty"] or ""),
        "grade": _grade_of(row),
        "topics": ",".join(mounts.get(row["id"], [])),
        "sources": ",".join(links.get(row["id"], [])),
        "extensions": ",".join(sorted(extensions_to_object(row["extensions"]))),
    }
    for key, value in values.items():
        seen = fields.setdefault(key, {value})
        seen.add(value)
