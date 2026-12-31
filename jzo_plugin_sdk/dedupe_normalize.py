from __future__ import annotations
import difflib
import hashlib
import re
import unicodedata
from typing import Any, Iterable
from app.core import wire
from jzo_plugin_sdk.dedupe_ext import extension_entry
from app.core.content import latex_norm, latex_style_dict
from app.core.content.question_parser import normalize_latex
_LAYOUT_PUNCT = "，。、；：！？“”‘’"
def _compare_form(value: Any) -> str:
    if not isinstance(value, str) or not value:
        return ""
    return latex_norm.clean(normalize_latex(value), compare=True)["text"]
def normalize_text(value: Any) -> str:
    if not isinstance(value, str) or not value:
        return ""
    text = _compare_form(value)
    for junk in _LAYOUT_PUNCT:
        text = text.replace(junk, "")
    text = unicodedata.normalize("NFKC", text)
    return "".join(text.split())
def _json_list(raw: Any) -> list[Any]:
    if isinstance(raw, list):
        return raw
    if not isinstance(raw, str) or not raw.strip():
        return []
    try:
        parsed = wire.loads(raw)
    except (wire.JSONDecodeError, TypeError):
        return []
    return parsed if isinstance(parsed, list) else []
def normalized_options(raw: Any) -> list[str]:
    bodies: list[str] = []
    for item in _json_list(raw):
        bodies.append(normalize_text(item.get("content")) if isinstance(item, dict) else normalize_text(item))
    return sorted(bodies)
def image_uris(extensions_raw: Any) -> list[str]:
    entry = extension_entry(extensions_raw, "images")
    images = entry.get("images") if entry else None
    if not isinstance(images, list):
        return []
    out: list[str] = []
    for image in images:
        if isinstance(image, dict):
            out.append(normalize_text(image.get("uri")))
        elif isinstance(image, str):
            out.append(normalize_text(image))
    return out
def fingerprint(question_type: Any, stem: Any, options_raw: Any,
                extensions_raw: Any = "[]") -> str:
    parts = [
        str(question_type or ""),
        normalize_text(stem),
        "\x1e".join(normalized_options(options_raw)),
        "\x1e".join(sorted(image_uris(extensions_raw))), ]
    return hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest()
def _mark_of(row: Any) -> str:
    return fingerprint(row["type"], row["stem"], row["options"], row["extensions"])
SKELETON_PLACEHOLDER = "\x11"        # 一个数学段 = 一个占位符，只保顺序与个数
FRACTION_OPERATOR = "/"              # \frac{a}{b} 与 a/b 的公共签名形
COMMAND_MARK = "\x1c"                # 命令名前缀：把 \cap 与 c-a-p 三个字母分开
SEGMENT_MARK = "\x1e"                # 被正文隔开的两串数学之间：$a$ 且 $b$ ≠ $ab$
GROUP_OPEN = "("                     # \frac 分子/分母（多 token 时）的显式分组
GROUP_CLOSE = ")"
MAX_FRACTION_DEPTH = 6               # 分数嵌套上限：超过就按「读不动」处理，不递归到底
SKELETON_LEVELS = {
    "certain": 1.0,          # 确定：四要素指纹全等，骨架门槛只是形式
    "very_similar": 0.92,    # 很像：骨架高度相似且签名全等
    "fairly_similar": 0.75,  # 较像：骨架像但签名差在符号或数字上
    "possible": 0.55,        # 可能：只当召回提示，永不据此判重
}
LEVEL_LABELS = {
    "certain": "确定",
    "very_similar": "很像",
    "fairly_similar": "较像",
    "possible": "可能", }
LEVEL_ORDER = ("certain", "very_similar", "fairly_similar", "possible")
LEVEL_CEILING = {"certain": 100, "very_similar": 89, "fairly_similar": 69, "possible": 49}
LEVEL_FLOOR = {"certain": 90, "very_similar": 75, "fairly_similar": 55, "possible": 30}
TIER_LEVELS = {
    "strict": ("certain",),
    "standard": ("certain", "very_similar"),
    "loose": LEVEL_ORDER, }
TIER_LABELS = {"strict": "严", "standard": "标准", "loose": "宽"}
DEFAULT_TIER = "loose"        # 判据 3.2：初查默认停在最宽档，宁可多收
SIGNAL_WEIGHTS = {"mark": 100, "signature": 40, "skeleton": 30, "numbers": 20, "answer": 10}
CALIBRATED_TOTAL = SIGNAL_WEIGHTS["signature"] + SIGNAL_WEIGHTS["skeleton"] \
    + SIGNAL_WEIGHTS["numbers"] + SIGNAL_WEIGHTS["answer"]
SIGNAL_LABELS = {
    "mark": "四要素指纹全等",
    "signature": "公式签名全等",
    "skeleton": "正文骨架相似",
    "numbers": "数字序列一致",
    "answer": "答案一致", }
_SIGN_TRANSPARENT = frozenset({
    "left", "right", "displaystyle", "quad", "qquad", "thinspace", "negthinspace",
    "nonumber", "notag", "label", "tag", "mathrm", "mathit", "mathsf", "mathtt",
    "text", "mbox", "textrm", "operatorname", })
_SIGN_TEXT_COMMANDS = frozenset({"text", "mbox", "textrm", "operatorname"})
_SIGN_DROP = frozenset("{}~")
_SIGN_DROP_CONTROLS = frozenset({",", ";", ":", "!", " ", "\t"})
_BARE_NUMBER = re.compile(r"\d+(?:\.\d+)*")
def _grade_of(row: Any) -> str:
    entry = extension_entry(row["extensions"], "grade")
    return normalize_text(entry.get("grade")) if entry else ""
