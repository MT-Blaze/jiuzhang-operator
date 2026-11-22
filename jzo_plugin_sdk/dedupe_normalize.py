"""查重判据纯函数层（一）：归一、四要素指纹与骨架/签名常量。

**来源**：本模块整块搬自 ``app/core/bank/engine/dedupe.py``（原 914 行撞破 800 行上限），
搬运动作为纯 extract-module——函数体、常量值、注释、判据口径逐字未改，
``dedupe`` 原位 re-export 全部名字，所有调用点（``api/pending.py``、``pending/pool/service.py``、
``pending/dedupe/engine.py``、``tests/*``）语义不变。

**边界**：这里只有**字符串与结构**的比对，不碰数据库、不起事务、不认识「批次」或「池子」。
读库扫描与收敛合并事务仍住 ``engine/dedupe.py``；中转站侧的配图内容哈希住 ``pending/dedupe/compare.py``。

**禁区**：
- 指纹口径的唯一事实来源在这里（题型 ‖ 归一题干 ‖ 归一选项 ‖ 归一配图），别处不得另说一套；
- **绝不去括号、运算符与任何 ASCII 标点**，宁可漏报不可误报——误报的下一站是删数据；
- 百分比只是档位内排序的刻度，措辞只说「很像」，不许说「98% 是同一道题」（台账第 52 条）；
- 骨架只负责召回，签名全等才判重；语义等价（``0.5`` vs ``rac{1}{2}``）这里抓不到，交给池内肉眼。
"""

from __future__ import annotations

import difflib
import hashlib
import re
import unicodedata
from typing import Any, Iterable

from app.core import wire
from jzo_plugin_sdk.dedupe_ext import EXT_IMAGES_KEY, extensions_to_object
from app.core.content import latex_norm, latex_style_dict
from app.core.content.question_parser import normalize_latex


# 只收「排版级」中文标点，且必须在 NFKC 之前删：NFKC 会把「，」变成「,」，
# 而 ASCII 逗号在 $\{a,b\}$ 里是有含义的，删不得。
_LAYOUT_PUNCT = "，。、；：！？“”‘’"


# ------------------------------------------------------------------ 归一与指纹

def _compare_form(value: Any) -> str:
    """比对态归一后的题面：先旧口径（定界符＋等价记号），再写法字典的比对尺子。

    顺序不能反——``normalize_for_compare`` 只认 ``$`` 定界符，``\\(x\\)`` 要先由
    ``normalize_latex`` 换成 ``$x$``。军令 #32 · S2 起，指纹算的就是这一层的产物：
    ``\\dfrac``/``\\frac``、``x^2``/``x^{2}``、``\\frac12``/``\\frac{1}{2}``、
    ``\\left(``/``(\\,`` 这类同义写法从此撞进同一个指纹（判据 2.1、2.6）。
    """
    if not isinstance(value, str) or not value:
        return ""
    return latex_norm.clean(normalize_latex(value), compare=True)["text"]


def normalize_text(value: Any) -> str:
    """题面文本的排版级归一；非字符串一律归成空串，不猜内容。"""
    if not isinstance(value, str) or not value:
        return ""
    text = _compare_form(value)
    for junk in _LAYOUT_PUNCT:
        text = text.replace(junk, "")
    text = unicodedata.normalize("NFKC", text)
    return "".join(text.split())


def _json_list(raw: Any) -> list[Any]:
    """库内 JSON 列 → Python 数组。坏 JSON 按空数组处理：归一不许让扫描崩在一条脏行上。"""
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
    """选项内容归一后**排序**：字母顺序不同、正文相同 ⇒ 同一个指纹。"""
    bodies: list[str] = []
    for item in _json_list(raw):
        bodies.append(normalize_text(item.get("content")) if isinstance(item, dict) else normalize_text(item))
    return sorted(bodies)


def image_uris(extensions_raw: Any) -> list[str]:
    """配图 URI 列表。``core-bank.images`` 是底座自己的条目，可以读；入指纹前排序。"""
    entry = extensions_to_object(extensions_raw).get(EXT_IMAGES_KEY)
    images = entry.get("images") if isinstance(entry, dict) else None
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
    """题面指纹。题型也入摘要：题干相同但一为选择一为填空是两种用法，不并。"""
    parts = [
        str(question_type or ""),
        normalize_text(stem),
        "\x1e".join(normalized_options(options_raw)),
        "\x1e".join(sorted(image_uris(extensions_raw))),
    ]
    return hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest()


def _mark_of(row: Any) -> str:
    return fingerprint(row["type"], row["stem"], row["options"], row["extensions"])


# ---------------------------------------------------------- 骨架 / 签名 / 置信度
#
# 军令 #32 · S2（台账第 51、52 条）。跨来源同一题是漏报主因：中文正文认得最准、
# 公式最容易认岔，所以反过来用证据——
#   · **正文骨架**：数学段整段挖掉、按顺序留一个占位符，只留中文与标点，比相似度；
#     骨架只负责**召回**，不负责判重。
#   · **公式签名**：数学段里按顺序抽数字／单字母／运算符与关系符，排版命令透明，
#     但**符号一个都不省**（``\\cap`` 与 ``\\cup`` 必须分得开）；签名全等才判重。
#   · **置信度**：由确定信号加权，出「确定／很像／较像／可能」＋百分比与信号明细。
#     百分比只是排序用的刻度，措辞只说「很像」，不说「98% 是同一道题」。
# 分数归一形（判据 2.1）：``\\frac12`` 经写法字典已是 ``\\frac{1}{2}``，签名再把
# ``\\frac`` 读成中缀 ``/``，于是 ``\\frac12`` / ``\\frac{1}{2}`` / ``1/2`` 三者全等。
# 语义等价仍抓不到（``0.5`` vs ``\\frac{1}{2}``）——台账第 50 条写明的死线，交给池内肉眼。

SKELETON_PLACEHOLDER = "\x11"        # 一个数学段 = 一个占位符，只保顺序与个数
FRACTION_OPERATOR = "/"              # \frac{a}{b} 与 a/b 的公共签名形
COMMAND_MARK = "\x1c"                # 命令名前缀：把 \cap 与 c-a-p 三个字母分开
SEGMENT_MARK = "\x1e"                # 被正文隔开的两串数学之间：$a$ 且 $b$ ≠ $ab$
GROUP_OPEN = "("                     # \frac 分子/分母（多 token 时）的显式分组
GROUP_CLOSE = ")"
MAX_FRACTION_DEPTH = 6               # 分数嵌套上限：超过就按「读不动」处理，不递归到底

# 门槛表＝唯一一把尺子（旧 0.92 的「高度相似」并入这里的 very_similar 档）。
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
    "possible": "可能",
}
LEVEL_ORDER = ("certain", "very_similar", "fairly_similar", "possible")
# 百分比只是**档位内排序**的刻度：每档一个区间，命中信号的权重和在区间里插值。
# 上限的存在是为了让「很像」永远不可能显示成 95%——措辞只能说写法像，不能说
# 「98% 是同一道题」（台账第 52 条）。
LEVEL_CEILING = {"certain": 100, "very_similar": 89, "fairly_similar": 69, "possible": 49}
LEVEL_FLOOR = {"certain": 90, "very_similar": 75, "fairly_similar": 55, "possible": 30}

# 三档门槛：严＝只收指纹全等；标准＝另加「骨架高相似且签名全等」；宽＝较像/可能也进池。
TIER_LEVELS = {
    "strict": ("certain",),
    "standard": ("certain", "very_similar"),
    "loose": LEVEL_ORDER,
}
TIER_LABELS = {"strict": "严", "standard": "标准", "loose": "宽"}
DEFAULT_TIER = "loose"        # 判据 3.2：初查默认停在最宽档，宁可多收

# 置信度权重：只由确定信号加权。四项「比对侧」信号加起来正好 100，用来在档位区间里
# 插值出百分比；`mark`（四要素指纹全等）是另一把尺子——它自己就是「确定」，不参与插值。
SIGNAL_WEIGHTS = {"mark": 100, "signature": 40, "skeleton": 30, "numbers": 20, "answer": 10}
CALIBRATED_TOTAL = SIGNAL_WEIGHTS["signature"] + SIGNAL_WEIGHTS["skeleton"] \
    + SIGNAL_WEIGHTS["numbers"] + SIGNAL_WEIGHTS["answer"]
SIGNAL_LABELS = {
    "mark": "四要素指纹全等",
    "signature": "公式签名全等",
    "skeleton": "正文骨架相似",
    "numbers": "数字序列一致",
    "answer": "答案一致",
}

# 签名里当透明的东西：排版命令与文字命令（文字命令的内容仍按字符进签名）。
_SIGN_TRANSPARENT = frozenset({
    "left", "right", "displaystyle", "quad", "qquad", "thinspace", "negthinspace",
    "nonumber", "notag", "label", "tag", "mathrm", "mathit", "mathsf", "mathtt",
    "text", "mbox", "textrm", "operatorname",
})
_SIGN_TEXT_COMMANDS = frozenset({"text", "mbox", "textrm", "operatorname"})
# 签名里丢掉的字符：花括号与波浪号只是分组，比对态已由写法字典补齐括号。
_SIGN_DROP = frozenset("{}~")
_SIGN_DROP_CONTROLS = frozenset({",", ";", ":", "!", " ", "\t"})
# 正文裸数字（第 57 条后数字住在正文里），口径与 _scan_math 的数字一致。
_BARE_NUMBER = re.compile(r"\d+(?:\.\d+)*")




def _grade_of(row: Any) -> str:
    entry = extensions_to_object(row["extensions"]).get("org.jiuzhang.core-bank.grade")
    return normalize_text(entry.get("grade")) if isinstance(entry, dict) else ""
