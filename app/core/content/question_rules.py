"""题目内容规范化规则：罗马数字小问题头、题头分值、选项图改判。

三类规则都只在“该改的位置”动手，且全部幂等：
1. 罗马数字小问题头只认题头位置（行首 / 句末标点后 / 答案后 / 数字小问后），
   小写统一 ``$(i)$``，大写统一 ``$(\\mathrm{I})$``；正文引用保守不动；
2. 只剥题干最开头的完整分值括号（``（17分）`` / ``（本小题满分 12 分）`` 等），
   括号内必须只是分值描述，后随空白/换行一并收走；
3. 某图挂在选项上、其余选项都没有图、题干含配图指代词时，改判为题干图：
   ``images[*].role`` 改 ``stem``，选项 ``image_ids`` 移除，题干末尾补独立图片块。

入口统一收在 :func:`apply_document_rules`，新解析链路、pending 保存入口与迁移共用。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

__all__ = [
    "DocumentRuleReport",
    "RomanStats",
    "apply_document_rules",
    "figure_reference",
    "normalize_roman_labels",
    "normalize_roman_text",
    "reclassify_option_figures",
    "strip_leading_score_marker",
    "strip_score_in_source_env",
]

# ------------------------------------------------------------------ 通用扫描
_CODE_SPAN_RE = re.compile(r"```[\s\S]*?```|~~~[\s\S]*?~~~|`[^`\n]*`")


def _is_escaped(value: str, index: int) -> bool:
    cursor = index - 1
    while cursor >= 0 and value[cursor] == "\\":
        cursor -= 1
    return (index - cursor - 1) % 2 == 1


def _math_spans(value: str) -> list[tuple[int, int, int, int]]:
    """返回 ``(start, end, inner_start, inner_end)``，覆盖 $..$ / $$..$$ / \\(..\\) / \\[..\\]。"""
    spans: list[tuple[int, int, int, int]] = []
    index = 0
    size = len(value)
    while index < size:
        if value[index] == "\\" and not _is_escaped(value, index):
            token = value[index:index + 2]
            if token in (r"\(", r"\["):
                closing = r"\)" if token == r"\(" else r"\]"
                end = value.find(closing, index + 2)
                while end >= 0 and _is_escaped(value, end):
                    end = value.find(closing, end + 2)
                if end >= 0:
                    inner_start = index + 2
                    spans.append((index, end + 2, inner_start, end))
                    index = end + 2
                    continue
            index += 2
            continue
        if value.startswith("$$", index) and not _is_escaped(value, index):
            end = value.find("$$", index + 2)
            while end >= 0 and _is_escaped(value, end):
                end = value.find("$$", end + 2)
            if end >= 0:
                spans.append((index, end + 2, index + 2, end))
                index = end + 2
                continue
        if value[index] == "$" and not _is_escaped(value, index):
            end = index + 1
            while end < size:
                if value[end] == "\\" and end + 1 < size:
                    end += 2
                    continue
                if value[end] == "$":
                    break
                if value[end] == "\n":
                    end = size
                    break
                end += 1
            if end < size and value[end] == "$":
                spans.append((index, end + 1, index + 1, end))
                index = end + 1
                continue
        index += 1
    return spans


def _code_spans(value: str) -> list[tuple[int, int]]:
    if "`" not in value and "~~~" not in value:
        return []
    return [(match.start(), match.end()) for match in _CODE_SPAN_RE.finditer(value)]


def _overlaps(start: int, end: int, spans: list[tuple[int, int]]) -> bool:
    return any(start < span_end and end > span_start
               for span_start, span_end in spans)


# ------------------------------------------------------------------ 罗马数字
_LOWER_ROMANS = ("viii", "vii", "iii", "ii", "ix", "iv", "vi", "v", "i", "x")
_UPPER_ROMANS = ("VIII", "VII", "III", "II", "IX", "IV", "VI", "V", "I", "X")
_UNICODE_TO_UPPER = {
    "Ⅰ": "I", "Ⅱ": "II", "Ⅲ": "III", "Ⅳ": "IV", "Ⅴ": "V",
    "Ⅵ": "VI", "Ⅶ": "VII", "Ⅷ": "VIII", "Ⅸ": "IX", "Ⅹ": "X",
}
_LEGACY_UPPER = {"LLL": "III", "LL": "II", "LI": "II", "IL": "II", "L": "I"}
_WRAPPER = r"(?:\\left[ \t]*)?"
_WRAP_ARG = r"(?:\\(?:mathrm|text|rm|mathbf|operatorname)[ \t]*\{[ \t]*)?"
_LOWER_TOKEN = "(?P<lower>" + "|".join(_LOWER_ROMANS) + ")"
_UPPER_TOKEN = ("(?P<upper>(?:" + "|".join(_UPPER_ROMANS)
                + "|" + "|".join(sorted(_UNICODE_TO_UPPER, key=len, reverse=True))
                + "|" + "|".join(sorted(_LEGACY_UPPER, key=len, reverse=True))
                + "))")
_TOKEN = "(?:" + _LOWER_TOKEN + "|" + _UPPER_TOKEN + ")"
_OUTER_WRAP = r"(?:(?:\\mathrm|\\text|\\rm|\\mathbf|\\operatorname)[ \t]*\{[ \t]*)?"
_LABEL_PATTERN = (
    r"(?<![A-Za-z0-9_])"
    + _OUTER_WRAP + _WRAPPER + r"[（(][ \t]*(?:\$[ \t]*)?" + _WRAP_ARG
    + _TOKEN
    + r"[ \t]*\}?[ \t]*(?:\$[ \t]*)?(?:\\right[ \t]*)?[）)](?:\})?"
)
_LABEL_RE = re.compile(_LABEL_PATTERN)
_MALFORMED_RE = re.compile(
    r"(?<![A-Za-z0-9_])(?:\\left[ \t]*)?[（(][ \t]*\$[ \t]*"
    + _WRAP_ARG + _TOKEN
    + r"[ \t]*\}?[ \t]*\$[ \t]*(?:\\right[ \t]*)?[）)]"
)
_HEADER_PUNCT = frozenset("。；;！？!?．.：:】]")
_NUMERIC_ITEM_END_RE = re.compile(r"(?:[（(][ \t]*\d{1,2}[ \t]*[）)])[ \t]*$")
_ANSWER_END_RE = re.compile(r"(?:答案为|答案)[：:][ \t]*$")


def _canonical(token: str, lower: bool) -> str:
    if lower:
        return "$(" + token.lower() + ")$"
    if token in _UNICODE_TO_UPPER:
        roman = _UNICODE_TO_UPPER[token]
    elif token in _LEGACY_UPPER:
        roman = _LEGACY_UPPER[token]
    else:
        roman = token
    return r"$(\mathrm{" + roman + "})$"


def _label_info(match: re.Match[str]) -> tuple[bool, str, str]:
    lower = match.groupdict().get("lower")
    token = lower if lower is not None else match.group("upper")
    return lower is not None, str(token), _canonical(str(token), lower is not None)


def _starts_with_header_label(text: str) -> bool:
    """文本（去前导空白后）是否以小问题头起头；用于紧凑小问清单的续接判定。"""
    stripped = text.lstrip()
    offset = len(text) - len(stripped)
    if not stripped:
        return False
    match = _LABEL_RE.match(text, offset)
    if match:
        return True
    for start, end, inner_start, inner_end in _math_spans(text):
        if start != offset:
            continue
        inner = text[inner_start:inner_end]
        lead = len(inner) - len(inner.lstrip())
        if _LABEL_RE.match(inner, lead):
            return True
    return False


def _is_header(full_text: str, pos: int, *, list_mode: bool,
               prefix: str | None = None, token: str = "") -> bool:
    raw = full_text[:pos] if prefix is None else prefix
    trimmed = raw.rstrip(" \t\u3000\xa0\r")
    if not trimmed:
        return True
    if trimmed.endswith("\n"):
        return True
    if trimmed[-1] in _HEADER_PUNCT:
        return True
    if _ANSWER_END_RE.search(trimmed):
        return True
    if _NUMERIC_ITEM_END_RE.search(trimmed):
        return True
    if list_mode and raw != trimmed:
        previous = trimmed[-1]
        if previous == "$" and token in ("x", "X", "Ⅹ"):
            # ``$E$ （Ⅹ）`` 之类的随机变量不能当小问标号。
            return False
        if not (previous.isascii() and (previous.isalpha() or previous == "_")) \
                and previous != "\\":
            return True
    return False


def _gap_piece(gap: str) -> str:
    if not gap:
        return ""
    stripped = gap.strip()
    if not stripped:
        return gap
    if "\n" in stripped:
        return gap
    if re.fullmatch(r"[0-9]+(?:\.[0-9]+)?|[,;.，、；。]+", stripped):
        return gap
    lead = gap[: len(gap) - len(gap.lstrip())]
    trail = gap[len(gap.rstrip()):]
    return lead + "$" + stripped + "$" + trail


def _join_pieces(pieces: list[str]) -> str:
    out = ""
    for piece in pieces:
        if not piece:
            continue
        if out.endswith("$") and piece.startswith("$") \
                and not out.endswith("$$") and not piece.startswith("$$"):
            out += " "
        out += piece
    return out


@dataclass
class RomanStats:
    lower_hits: int = 0
    lower_changed: int = 0
    upper_hits: int = 0
    upper_changed: int = 0
    samples: list[tuple[str, str, str]] = field(default_factory=list)

    def merge(self, other: "RomanStats") -> None:
        self.lower_hits += other.lower_hits
        self.lower_changed += other.lower_changed
        self.upper_hits += other.upper_hits
        self.upper_changed += other.upper_changed
        if len(self.samples) < 8:
            self.samples.extend(other.samples[: 8 - len(self.samples)])


def _record(stats: RomanStats, lower: bool, original: str, output: str,
            changed: bool) -> None:
    if lower:
        stats.lower_hits += 1
        if changed:
            stats.lower_changed += 1
    else:
        stats.upper_hits += 1
        if changed:
            stats.upper_changed += 1
    if changed and len(stats.samples) < 8:
        stats.samples.append(("small" if lower else "large", original, output))


def normalize_roman_text(text: Any, *, compact_answer: bool = False) -> tuple[str, RomanStats]:
    """只把题头位置的罗马小问标号统一成公式写法，返回 ``(新文本, 统计)``。"""
    stats = RomanStats()
    if not isinstance(text, str) or not text:
        return (text if isinstance(text, str) else ""), stats
    if "(" not in text and "（" not in text:
        return text, stats
    original = text
    # 1) 畸形写法 `($i$)` / `（$Ⅰ$）`：括号里夹着 $，先整体收成标准写法。
    code_spans = _code_spans(text)
    malformed_edits: list[tuple[int, int, str, bool, str, str]] = []
    for match in _MALFORMED_RE.finditer(text):
        if _overlaps(match.start(), match.end(), code_spans):
            continue
        lower, token, canonical = _label_info(match)
        list_mode = compact_answer or _starts_with_header_label(text)
        if not _is_header(text, match.start(), list_mode=list_mode, token=token):
            continue
        malformed_edits.append(
            (match.start(), match.end(), canonical, lower, match.group(0), canonical))
    produced_spans: list[tuple[int, int]] = []
    if malformed_edits:
        pieces: list[str] = []
        cursor = 0
        produced_cursor = 0
        for start, end, replacement, lower, before, after in malformed_edits:
            chunk = text[cursor:start]
            pieces.append(chunk)
            produced_cursor += len(chunk)
            pieces.append(replacement)
            produced_spans.append((produced_cursor, produced_cursor + len(replacement)))
            produced_cursor += len(replacement)
            cursor = end
            _record(stats, lower, before, after, before != after)
        pieces.append(text[cursor:])
        text = "".join(pieces)

    # 2) 主扫描：数学段内拆出题头标签并保持其余公式完整；普通文本段直接替换。
    code_spans = _code_spans(text)
    math_spans = _math_spans(text)
    list_mode = compact_answer or _starts_with_header_label(text)
    edits: list[tuple[int, int, str, bool, str, str]] = []
    math_ranges: list[tuple[int, int]] = []
    for start, end, inner_start, inner_end in math_spans:
        if _overlaps(start, end, code_spans):
            continue
        if any(p_start <= start and end <= p_end for p_start, p_end in produced_spans):
            continue
        inner = text[inner_start:inner_end]
        hits = list(_LABEL_RE.finditer(inner))
        if not hits:
            continue
        selected: list[tuple[re.Match[str], bool, str, str]] = []
        for match in hits:
            lower, token, canonical = _label_info(match)
            label_pos = inner_start + match.start()
            between = inner[:match.start()]
            if not between.strip():
                is_header = _is_header(
                    text, start, list_mode=list_mode, token=token)
            else:
                is_header = _is_header(
                    text, label_pos, list_mode=list_mode,
                    prefix=text[:label_pos], token=token)
            if not is_header:
                continue
            selected.append((match, lower, canonical, match.group(0)))
        if not selected:
            continue
        pieces: list[str] = []
        cursor = 0
        for match, lower, canonical, original_label in selected:
            pieces.append(_gap_piece(inner[cursor:match.start()]))
            pieces.append(canonical)
            cursor = match.end()
        pieces.append(_gap_piece(inner[cursor:]))
        replacement = _join_pieces(pieces)
        span_changed = replacement != text[start:end]
        for match, lower, canonical, original_label in selected:
            _record(stats, lower, original_label, canonical,
                    span_changed and original_label != canonical)
        edits.append((start, end, replacement, False, text[start:end], replacement))
        math_ranges.append((start, end))

    # 普通文本段（跳过数学段与代码段）
    covered = sorted(math_ranges + code_spans)
    cursor = 0
    for start, end in covered + [(len(text), len(text))]:
        if start > cursor:
            gap = text[cursor:start]
            for match in _LABEL_RE.finditer(gap):
                absolute = cursor + match.start()
                lower, token, canonical = _label_info(match)
                if not _is_header(text, absolute, list_mode=list_mode,
                                  token=token):
                    continue
                _record(stats, lower, match.group(0), canonical,
                        match.group(0) != canonical)
                edits.append((absolute, cursor + match.end(), canonical, lower,
                              match.group(0), canonical))
        cursor = max(cursor, end)

    if not edits:
        return text, stats
    # 数学段替换与普通文本替换按位置排序；数学段已覆盖内部，普通段不会重叠。
    edits.sort(key=lambda item: item[0])
    pieces = []
    cursor = 0
    for start, end, replacement, lower, before, after in edits:
        if start < cursor:
            continue
        piece_before = text[cursor:start]
        if piece_before:
            pieces.append(piece_before)
        if pieces and pieces[-1].endswith("$") and replacement.startswith("$") \
                and not pieces[-1].endswith("$$"):
            pieces.append(" ")
        pieces.append(replacement)
        next_char = text[end:end + 1]
        if replacement.endswith("$") and next_char == "$":
            pieces.append(" ")
        cursor = end
    pieces.append(text[cursor:])
    updated = "".join(pieces)
    if updated == original:
        return text, stats
    return updated, stats


def normalize_roman_labels(text: Any, *, compact_answer: bool = False) -> str:
    """题头罗马标号统一（幂等）；正文引用不动。"""
    return normalize_roman_text(text, compact_answer=compact_answer)[0]


# ------------------------------------------------------------------ 题头分值
_SCORE_INNER_RE = re.compile(
    r"^(?:(?:本题|本小题|每小题|本大题|满分|共)[\s]*)*"
    r"[0-9０-９]+(?:[.．][0-9０-９]+)?[\s]*分[\s]*$"
)
_SCORE_PAIRS = (("（", "）"), ("(", ")"), ("【", "】"), ("[", "]"))
_SOURCE_ENV_RE = re.compile(
    r"(\\begin\{(?:question|problem)\}(?:\[[^\]]*\])?)")


def strip_leading_score_marker(text: Any) -> tuple[str, str]:
    """剥掉题干最开头的完整分值括号，返回 ``(新文本, 被剥标记)``；不命中原样返回。"""
    if not isinstance(text, str) or not text:
        return (text if isinstance(text, str) else ""), ""
    cursor = 0
    size = len(text)
    while cursor < size and text[cursor].isspace():
        cursor += 1
    if cursor >= size:
        return text, ""
    for opening, closing in _SCORE_PAIRS:
        if not text.startswith(opening, cursor):
            continue
        stop = text.find(closing, cursor + len(opening))
        if stop < 0:
            continue
        inner = text[cursor + len(opening):stop]
        if not _SCORE_INNER_RE.match(inner):
            continue
        end = stop + len(closing)
        while end < size and text[end].isspace():
            end += 1
        rest = text[end:]
        if not rest.strip():
            return text, ""
        return rest, text[:end]
    return text, ""


def strip_score_in_source_env(text: Any) -> tuple[str, str]:
    """exam-zh 源码：只剥题干环境开头紧跟的分值括号。"""
    if not isinstance(text, str) or not text:
        return (text if isinstance(text, str) else ""), ""
    match = _SOURCE_ENV_RE.search(text)
    if not match:
        return text, ""
    rest = text[match.end():]
    cleaned, marker = strip_leading_score_marker(rest)
    if not marker:
        # 保留环境后原有空白
        return text, ""
    # 保留一个换行，题干环境后的第一行小问标号仍处在行首。
    return text[:match.end()] + "\n" + cleaned, marker


# ------------------------------------------------------------------ 配图指代与选项图改判
_FIG_BAD = ("试图", "意图", "地图", "蓝图", "构图", "绘图", "制图", "插图",
            "版图", "企图", "图谋", "贪图")
_FIG_REF_RE = re.compile(
    r"(?:如|见|下|上|由|据|根据|观察|结合|从|看|参照|参考|对照|依照|按照)\s*图"
    r"|图\s*(?:中|上|下|所示|示|象|像|形|内|里|[0-9０-９①②③④⑤⑥⑦⑧⑨⑩]"
    r"|[一二三四五六七八九十]+)"
    r"|图(?:所示|象|像)"
)
_IMAGE_MD_RE = re.compile(r"!\[[^\]]*\]\(\s*([^)\s][^)]*?)\s*\)")


def figure_reference(text: Any) -> bool:
    """题干是否含配图指代词（如图/图中/图象/图所示/下图/上图/见图…）。"""
    if not isinstance(text, str) or "图" not in text:
        return False
    for match in _FIG_REF_RE.finditer(text):
        index = text.find("图", match.start(), match.end())
        if index < 0:
            continue
        window = text[max(0, index - 2): index + 3]
        if any(bad in window for bad in _FIG_BAD):
            continue
        return True
    return False


@dataclass
class FigureStats:
    hit: bool = False
    option_key: str = ""
    images: list[str] = field(default_factory=list)
    moved_markdown: int = 0
    appended: list[str] = field(default_factory=list)


def _image_markdown(uri: str, image_id: str) -> str:
    target = (uri or "").strip() or ("asset://" + image_id)
    return "![](" + target + ")" if target else ""


def _image_refs_in(text: str) -> list[tuple[int, int, str]]:
    return [(m.start(), m.end(), m.group(1).strip())
            for m in _IMAGE_MD_RE.finditer(text or "")]


def reclassify_option_figures(document: dict[str, Any]) -> FigureStats:
    """单选项配图且题干含图指代 → 图片改判题干图，并补题干末尾独立图片块。"""
    stats = FigureStats()
    if not isinstance(document, dict):
        return stats
    images = document.get("images")
    options = document.get("options")
    if not isinstance(options, list):
        return stats
    image_rows = ([item for item in images if isinstance(item, dict)]
                  if isinstance(images, list) else [])
    option_rows = [item for item in options if isinstance(item, dict)]
    if not option_rows:
        return stats
    stem = document.get("stem")
    if not isinstance(stem, str) or not figure_reference(stem):
        return stats

    def option_key(option: dict[str, Any]) -> str:
        return str(option.get("key") or "").strip().upper()

    by_uri: dict[str, dict[str, Any]] = {}
    for row in image_rows:
        uri = str(row.get("uri") or "").strip()
        image_id = str(row.get("id") or "").strip()
        for token in (uri, "asset://" + image_id if image_id else ""):
            if token:
                by_uri.setdefault(token, row)

    option_images: list[tuple[dict[str, Any], list[str], list[tuple[int, int, str]]]] = []
    for option in option_rows:
        key = option_key(option)
        ids: list[str] = []
        for image_id in option.get("image_ids") or []:
            text_id = str(image_id or "").strip()
            if text_id and text_id not in ids:
                ids.append(text_id)
        for row in image_rows:
            if str(row.get("role") or "") != "option":
                continue
            row_key = str(row.get("option_key") or "").strip().upper()
            image_id = str(row.get("id") or "").strip()
            if image_id and row_key == key and image_id not in ids:
                ids.append(image_id)
        content = option.get("content") if isinstance(option.get("content"), str) else ""
        refs = _image_refs_in(content)
        if ids or refs:
            option_images.append((option, ids, refs))
    if len(option_images) != 1:
        return stats

    target, target_ids, target_refs = option_images[0]
    key = option_key(target)
    converted_rows: list[dict[str, Any]] = []
    for image_id in target_ids:
        row = next((item for item in image_rows
                    if str(item.get("id") or "").strip() == image_id), None)
        if row is not None and row not in converted_rows:
            converted_rows.append(row)
    for row in image_rows:
        if str(row.get("role") or "") == "option" \
                and str(row.get("option_key") or "").strip().upper() == key \
                and row not in converted_rows:
            converted_rows.append(row)
    # 选项正文里的 Markdown 图（没有 images 行也照搬）
    markdown_uris: list[str] = []
    for _start, _end, uri in target_refs:
        row = by_uri.get(uri)
        if row is not None and row not in converted_rows:
            converted_rows.append(row)
        if uri not in markdown_uris:
            markdown_uris.append(uri)

    if not converted_rows and not markdown_uris:
        return stats

    snippets: list[str] = []
    converted_uris: list[str] = []
    for row in converted_rows:
        image_id = str(row.get("id") or "").strip()
        uri = str(row.get("uri") or "").strip()
        row["role"] = "stem"
        row.pop("option_key", None)
        stats.images.append(image_id)
        token_uri = uri or ("asset://" + image_id if image_id else "")
        if token_uri:
            converted_uris.append(token_uri)
        snippet = _image_markdown(uri, image_id)
        if snippet and snippet not in snippets:
            snippets.append(snippet)
    for uri in markdown_uris:
        if uri and uri not in converted_uris:
            converted_uris.append(uri)
        if uri and ("![](" + uri + ")") not in snippets:
            snippets.append("![](" + uri + ")")

    remaining = [image_id for image_id in target_ids
                 if image_id not in stats.images]
    if remaining:
        target["image_ids"] = remaining
    else:
        target.pop("image_ids", None)

    content = target.get("content") if isinstance(target.get("content"), str) else ""
    if content:
        def drop_ref(match: re.Match[str]) -> str:
            uri = match.group(1).strip()
            if uri in converted_uris or uri in markdown_uris:
                stats.moved_markdown += 1
                return ""
            return match.group(0)
        cleaned = _IMAGE_MD_RE.sub(drop_ref, content)
        if cleaned != content:
            cleaned = re.sub(r"[ \t]+\n", "\n", cleaned)
            cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
            target["content"] = cleaned

    def already_in(uri: str, image_id: str) -> bool:
        if uri and uri in stem:
            return True
        if image_id and ("asset://" + image_id) in stem:
            return True
        return False

    to_append: list[str] = []
    for row in converted_rows:
        image_id = str(row.get("id") or "").strip()
        uri = str(row.get("uri") or "").strip()
        snippet = _image_markdown(uri, image_id)
        if snippet and not already_in(uri, image_id) and snippet not in to_append:
            to_append.append(snippet)
    for uri in markdown_uris:
        snippet = "![](" + uri + ")" if uri else ""
        if snippet and uri not in stem and snippet not in to_append:
            to_append.append(snippet)
    if to_append:
        body = stem.rstrip()
        appended = "\n\n".join(to_append)
        document["stem"] = (body + "\n\n" + appended) if body else appended
        stats.appended = to_append
    stats.hit = True
    stats.option_key = key
    return stats


# ------------------------------------------------------------------ 统一收口
@dataclass
class DocumentRuleReport:
    roman_lower_hits: int = 0
    roman_lower_changed: int = 0
    roman_upper_hits: int = 0
    roman_upper_changed: int = 0
    score_changed: int = 0
    figure_docs: int = 0
    figure_images: int = 0
    roman_samples: list[tuple[str, str, str]] = field(default_factory=list)
    figure_samples: list[tuple[str, str, list[str]]] = field(default_factory=list)

    @property
    def roman_hits(self) -> int:
        return self.roman_lower_hits + self.roman_upper_hits

    @property
    def roman_changed(self) -> int:
        return self.roman_lower_changed + self.roman_upper_changed

    def add_roman(self, stats: RomanStats) -> None:
        self.roman_lower_hits += stats.lower_hits
        self.roman_lower_changed += stats.lower_changed
        self.roman_upper_hits += stats.upper_hits
        self.roman_upper_changed += stats.upper_changed
        if len(self.roman_samples) < 8:
            self.roman_samples.extend(stats.samples[: 8 - len(self.roman_samples)])


def apply_document_rules(document: Any, *, roman: bool = True,
                         figures: bool = True,
                         score: bool = True) -> DocumentRuleReport:
    """对一道题的契约文档原地应用三类规则；幂等。"""
    report = DocumentRuleReport()
    if not isinstance(document, dict):
        return report

    def clean_field(value: Any, *, compact: bool = False) -> str:
        if not isinstance(value, str) or not value:
            return value if isinstance(value, str) else ""
        if not roman:
            return value
        updated, stats = normalize_roman_text(value, compact_answer=compact)
        report.add_roman(stats)
        return updated

    stem = document.get("stem")
    if isinstance(stem, str) and stem:
        updated = stem
        if score:
            updated, marker = strip_leading_score_marker(updated)
            if marker:
                report.score_changed += 1
        updated = clean_field(updated)
        if updated != stem:
            document["stem"] = updated
    prompt = document.get("prompt")
    if isinstance(prompt, str) and prompt:
        updated = clean_field(prompt)
        if updated != prompt:
            document["prompt"] = updated
    options = document.get("options")
    if isinstance(options, list):
        for option in options:
            if isinstance(option, dict) and isinstance(option.get("content"), str):
                updated = clean_field(option["content"])
                if updated != option["content"]:
                    option["content"] = updated
    solution = document.get("solution")
    if isinstance(solution, str) and solution:
        updated = clean_field(solution)
        if updated != solution:
            document["solution"] = updated
    solutions = document.get("solutions")
    if isinstance(solutions, list):
        for item in solutions:
            if isinstance(item, dict) and isinstance(item.get("content"), str):
                updated = clean_field(item["content"])
                if updated != item["content"]:
                    item["content"] = updated
    answer = document.get("answer")
    if isinstance(answer, dict):
        for key in ("content", "final"):
            value = answer.get(key)
            if isinstance(value, str) and value:
                updated = clean_field(value, compact=True)
                if updated != value:
                    answer[key] = updated
    elif isinstance(answer, str) and answer:
        updated = clean_field(answer, compact=True)
        if updated != answer:
            document["answer"] = updated

    if figures:
        fig = reclassify_option_figures(document)
        if fig.hit:
            report.figure_docs += 1
            report.figure_images += len(fig.images) + fig.moved_markdown
            if len(report.figure_samples) < 8:
                report.figure_samples.append(
                    (str(document.get("id") or ""), fig.option_key, list(fig.images)))
    return report
