r"""unit_norm 的纯词表：单位表、百分位统计名词、字母单位维度与局部量词维度。

单位符号一律映射到 \mathrm{} 内的正体写法：复合单位的点乘写 \cdot，
负指数写 ^{...}。中文单位只作正文匹配，不进公式。
"""

from __future__ import annotations

# 单个符号单位：原文记号 → \mathrm 内正文。
_SIMPLE_SYMBOLS = {
    "MPa": "MPa", "kPa": "kPa", "kHz": "kHz", "MHz": "MHz",
    "km": "km", "dm": "dm", "cm": "cm", "mm": "mm",
    "kg": "kg", "mg": "mg", "mL": "mL", "mol": "mol", "min": "min",
    "Pa": "Pa", "Hz": "Hz",
    "kW": "kW", "MW": "MW", "GW": "GW", "mW": "mW",
    "kN": "kN", "kV": "kV", "mA": "mA", "kA": "kA",
    "\u03a9": "\\Omega", "k\u03a9": "k\\Omega", "M\u03a9": "M\\Omega",
    "m\u00b2": "m^{2}", "m\u00b3": "m^{3}",
    "cm\u00b2": "cm^{2}", "cm\u00b3": "cm^{3}",
    "mm\u00b2": "mm^{2}", "mm\u00b3": "mm^{3}",
    "dm\u00b2": "dm^{2}", "dm\u00b3": "dm^{3}",
    "km\u00b2": "km^{2}", "km\u00b3": "km^{3}",
}

# 斜杠复合单位：ISO 80000 常见导出单位，指数一律 ^{n}。
_SLASH_UNITS = {
    "km/h": "km/h", "m/s": "m/s",
    "m/s\u00b2": "m/s^{2}", "m/s\u00b3": "m/s^{3}",
    "m\u00b2/s": "m^{2}/s", "m\u00b3/s": "m^{3}/s",
    "kg/m\u00b3": "kg/m^{3}", "kg/m\u00b2": "kg/m^{2}",
    "g/cm\u00b3": "g/cm^{3}", "g/L": "g/L", "g/mL": "g/mL",
    "mol/L": "mol/L", "mol/m\u00b3": "mol/m^{3}",
    "N/m\u00b2": "N/m^{2}", "N/m": "N/m",
    "J/kg": "J/kg", "W/m\u00b2": "W/m^{2}", "rad/s": "rad/s",
}

# 点乘复合单位：键用 U+00B7（·），导入时自动补齐其它点乘字符的同义键。
_DOT_UNITS = {
    "km\u00b7h\u207b\u00b9": "km\\cdot h^{-1}",
    "m\u00b7s\u207b\u00b9": "m\\cdot s^{-1}",
    "m\u00b7s\u207b\u00b2": "m\\cdot s^{-2}",
    "N\u00b7m": "N\\cdot m",
    "J\u00b7s": "J\\cdot s",
    "J\u00b7K\u207b\u00b9": "J\\cdot K^{-1}",
    "J\u00b7kg\u207b\u00b9": "J\\cdot kg^{-1}",
    "W\u00b7m\u207b\u00b2": "W\\cdot m^{-2}",
    "W\u00b7m\u207b\u00b9\u00b7K\u207b\u00b9": "W\\cdot m^{-1}\\cdot K^{-1}",
    "Pa\u00b7s": "Pa\\cdot s",
    "kg\u00b7m\u207b\u00b3": "kg\\cdot m^{-3}",
    "kg\u00b7m\u00b2": "kg\\cdot m^{2}",
    "kg\u00b7m/s\u00b2": "kg\\cdot m/s^{2}",
    "kg\u00b7m\u00b2/s\u00b2": "kg\\cdot m^{2}/s^{2}",
    "kg\u00b7m\u00b2/s\u00b3": "kg\\cdot m^{2}/s^{3}",
    "g\u00b7cm\u207b\u00b3": "g\\cdot cm^{-3}",
    "mol\u00b7L\u207b\u00b9": "mol\\cdot L^{-1}",
    "\u03a9\u00b7m": "\\Omega\\cdot m",
    "\u03a9\u00b7cm": "\\Omega\\cdot cm",
    "A\u00b7m\u00b2": "A\\cdot m^{2}",
    "V\u00b7m\u207b\u00b9": "V\\cdot m^{-1}",
    "kW\u00b7h": "kW\\cdot h",
}

# 同一个点乘可能被录成不同码位；全部映射到同一条正体写法。
_DOT_ALTS = ("\u22c5", "\u2219", "\u30fb")

SYMBOL_LATEX = {}
SYMBOL_LATEX.update(_SIMPLE_SYMBOLS)
SYMBOL_LATEX.update(_SLASH_UNITS)
for _key, _latex in _DOT_UNITS.items():
    for _alt in ("\u00b7",) + _DOT_ALTS:
        SYMBOL_LATEX[_key.replace("\u00b7", _alt)] = _latex
SYMBOL_ORDER = sorted(SYMBOL_LATEX, key=len, reverse=True)

SINGLE_LETTERS = frozenset("m s g h t L N J W V A K".split())
CJK_UNITS = (
    "立方厘米", "立方毫米", "立方分米", "立方千米", "立方米",
    "平方厘米", "平方毫米", "平方分米", "平方千米", "平方米", "平方公里",
    "千瓦时", "摄氏度", "毫秒", "微秒", "公顷",
    "牛顿", "帕斯卡", "焦耳", "瓦特", "伏特", "安培", "欧姆", "赫兹", "摩尔",
    "毫升", "升",
    "厘米", "千米", "毫米", "分米", "千克", "毫克", "分钟", "小时",
    "米", "克", "吨", "秒", "分", "人", "年", "月", "日", "天", "题", "页", "元",
)
CJK_ORDER = sorted(CJK_UNITS, key=len, reverse=True)
PCT_STAT_NOUNS = ("分位数", "百分位", "分位点")

# 小维度表（不是学科画像）：单字母单位自己的维度，上标只区分面积/体积。
LETTER_DIMS = {
    "m": frozenset({"长度"}), "s": frozenset({"时间"}), "h": frozenset({"时间"}),
    "g": frozenset({"质量"}), "t": frozenset({"质量"}), "L": frozenset({"体积"}),
    "N": frozenset({"力"}), "J": frozenset({"能量"}), "W": frozenset({"功率"}),
    "V": frozenset({"电压"}), "A": frozenset({"电流"}), "K": frozenset({"温度"}),
}
SUPERSCRIPT_DIMS = {"\u00b2": "面积", "\u00b3": "体积"}

# 量词 → 维度；顺序即优先级（功率先于能量，避免「功率」里的「功」抢词）。
DIM_NOUNS = (
    ("功率", ("电功率", "功率")),
    ("能量", ("做功", "能量", "热量", "功")),
    ("力", ("重力", "压力", "拉力", "推力", "摩擦力", "合力", "力")),
    ("长度", ("长度", "距离", "周长", "边长", "半径", "直径",
              "高度", "宽度", "深度", "厚度", "长", "宽", "高", "深", "厚")),
    ("时间", ("时间", "时长", "用时", "周期")),
    ("质量", ("质量", "重量", "重", "砝码")),
    ("体积", ("体积", "容积", "容量")),
    ("面积", ("面积",)),
    ("电压", ("电压",)),
    ("电流", ("电流",)),
    ("温度", ("温度",)),
)
# 速度不是单一维度单位，m 与 s 都可与其局部搭配；电流 A 不应被它收走。
EXTRA_DIM_NOUNS = (("速度", frozenset({"长度", "时间"})),)
# 通用过程词没有固定维度：明确量词缺席时，才按单位字母自身维度收。
PROCESS_NOUNS = ("经过", "超过", "购买", "达到", "约为")


def letter_dimension(token: str) -> frozenset[str]:
    """单字母单位（可带 ²/³）的维度集合；m²→面积、m³→体积。"""
    if len(token) > 1 and token[1] in SUPERSCRIPT_DIMS:
        return frozenset({SUPERSCRIPT_DIMS[token[1]]})
    return LETTER_DIMS.get(token[0], frozenset())


def latex_unit(token: str) -> str:
    r"""复合单位的 \mathrm 正文：去掉花括号按真实指数重写。"""
    text = token.replace("^", "").replace("{", "").replace("}", "")
    if text.endswith("2") and text[:-1] in {"m", "cm", "mm", "m/s"}:
        return text[:-1] + "^{2}"
    if text.endswith("3") and text[:-1] in {"m", "cm", "mm", "kg/m", "m/s"}:
        return text[:-1] + "^{3}"
    return text


def math_expr(unit) -> str:
    """公式里跟在右侧数字后面的单位写法（自己带前置细空/角度符）。"""
    if unit.kind == "temp":
        return "\\,^{\\circ}\\mathrm{" + unit.latex + "}"
    return {"pct": "\\,\\%", "deg": "^\\circ"}.get(
        unit.kind, "\\,\\mathrm{" + (unit.latex or unit.token) + "}")


def dimension_evidence(text: str, start: int, end: int,
                       unit_dims: frozenset[str] | None = None
                       ) -> tuple[str, frozenset[str]] | None:
    """±8 字窗口内找证据：明确量词优先；否则过程词按单位自身维度收。"""
    window = text[max(0, start - 8):end + 8]
    for noun, dims in EXTRA_DIM_NOUNS:
        if noun in window:
            return noun, dims
    for dim, nouns in DIM_NOUNS:
        for noun in nouns:
            if noun in window:
                return noun, frozenset({dim})
    if unit_dims:
        for noun in PROCESS_NOUNS:
            if noun in window:
                return noun, unit_dims
    return None
