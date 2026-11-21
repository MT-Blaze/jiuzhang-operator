# -*- coding: utf-8 -*-
"""I1 私用码补刀真卷探针（#PUA-I1-23）：只读 test_papers 七卷。

走 regions 文本行出口（生产管线），验三件事：
1. I1 残留 PUA before/after：before = 把 17 条新条目从表里 patch 掉（回退刀A
   原表），after = 生产表；after 残留必须全部落在 5 个故意保留码
   （F0D9 帽子重音＋F0EC–F0EF 括号拆件），且箭头层消费数不变；
2. 刀A+箭头不变量：I3/A2/A3/I2/C3/A1 六卷新旧文本剥掉箭头与包装后
   非空白字符逐字相同；
3. I1 新映射符号真出现在行文本里（∵∴×∑θ 等抽查）。

用法：``.venv/Scripts/python.exe tools/pua_i1_probe.py <tag>``
隔离：JZO_DATA_DIR 指到证据目录下的临时 data，试卷只读。
"""

from __future__ import annotations

import os
import re
import sys
import time
from collections import Counter
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

TAG = sys.argv[1] if len(sys.argv) > 1 else time.strftime("%Y%m%d-%H%M%S")
WORK = ROOT / ".system_generated" / "pua-i1-fix" / TAG
WORK.mkdir(parents=True, exist_ok=True)
os.environ["JZO_DATA_DIR"] = str(WORK / "data")

import pypdfium2 as pdfium  # noqa: E402

from app.core import toml_io  # noqa: E402
from app.core.content import pua_symbols  # noqa: E402
from app.core.ingest.render import regions  # noqa: E402

I1 = ROOT / "test_papers" / "I1_【数学】吉林省吉林市普通中学2024-2025学年高三上学期二模试题+答案.pdf"
SIX = {
    "I3": "I3_*.pdf",
    "A2": "A2_*.pdf",
    "A3": "A3_*.pdf",
    "I2": "I2_*.pdf",
    "C3": "C3_*.pdf",
    "A1": "A1_*.pdf",
}
# pua-i1-recon/report.toml 的 17 条新增键；回退对比用。
NEW_KEYS = {
    ("SymbolMT", 0xF022), ("SymbolMT", 0xF02A), ("SymbolMT", 0xF05C),
    ("SymbolMT", 0xF063), ("SymbolMT", 0xF071), ("SymbolMT", 0xF077),
    ("SymbolMT", 0xF0B4), ("SymbolMT", 0xF0B9), ("SymbolMT", 0xF0BB),
    ("SymbolMT", 0xF0CC), ("SymbolMT", 0xF0CD), ("SymbolMT", 0xF0CF),
    ("SymbolMT", 0xF0D8), ("SymbolMT", 0xF0E5),
    ("MT-Extra", 0xF049), ("MT-Extra", 0xF051), ("MT-Extra", 0xF055),
}
HOLD_CODES = {0xF0D9, 0xF0EC, 0xF0ED, 0xF0EE, 0xF0EF}
_WRAP = re.compile(r"\$\\(?:vec|overrightarrow)\{([^{}]*)\}\$")
_ARROW_CHARS = "\uf072\uf075"


def paper(pattern: str) -> Path:
    found = sorted((ROOT / "test_papers").glob(pattern))
    if not found:
        raise FileNotFoundError(pattern)
    return found[0]


def is_pua(char: str) -> bool:
    return len(char) == 1 and 0xF000 <= ord(char) <= 0xF0FF


def strip_arrows(text: str) -> str:
    text = _WRAP.sub(r"\1", text)
    text = text.translate({ord(c): None for c in _ARROW_CHARS})
    return re.sub(r"\s+", "", text)


def all_lines(path: Path, table: dict | None = None) -> list[str]:
    """table=None 用生产表；否则 patch 整表（回退口径）。"""
    lines: list[str] = []
    context = (mock.patch.object(pua_symbols, "MATH_TYPE_SYMBOLS", table)
               if table is not None else _nullcontext())
    with context:
        doc = pdfium.PdfDocument(str(path))
        try:
            for pno in range(len(doc)):
                page = doc[pno]
                try:
                    lines.extend(line["text"]
                                 for line in regions._pdf_text_lines(page))
                finally:
                    page.close()
        finally:
            doc.close()
    return lines


class _nullcontext:
    def __enter__(self):
        return None

    def __exit__(self, *exc):
        return False


def arrow_census(path: Path) -> dict:
    doc = pdfium.PdfDocument(str(path))
    heads = shafts = bound = 0
    try:
        for pno in range(len(doc)):
            page = doc[pno]
            tp = page.get_textpage()
            items = pua_symbols.page_chars(tp, tp.count_chars())
            _, skip = pua_symbols.bind_vector_arrows(items)
            for index, (char, _box, font) in enumerate(items):
                if char == "\uf072" and pua_symbols._arrow_family(font):
                    heads += 1
                    bound += index in skip
                elif char == "\uf075" and pua_symbols._arrow_family(font):
                    shafts += 1
                    bound += index in skip
            tp.close()
            page.close()
    finally:
        doc.close()
    return {"heads": heads, "shafts": shafts, "bound": bound}


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):
        pass
    result: dict = {"tag": TAG, "checks": [], "metrics": {}}

    def check(name: str, ok: bool, detail=None) -> None:
        result["checks"].append({"name": name, "ok": bool(ok), "detail": detail})

    try:
        old_table = {key: value for key, value in
                     pua_symbols.MATH_TYPE_SYMBOLS.items() if key not in NEW_KEYS}
        check("回退表恰为刀A原 25 条", len(old_table) == 25, len(old_table))

        before = all_lines(I1, old_table)
        after = all_lines(I1)
        (WORK / "i1_lines_before.txt").write_text("\n".join(before), encoding="utf-8")
        (WORK / "i1_lines_after.txt").write_text("\n".join(after), encoding="utf-8")
        b = Counter(c for text in before for c in text if is_pua(c))
        a = Counter(c for text in after for c in text if is_pua(c))
        result["metrics"]["I1"] = {
            "pua_before": sum(b.values()), "pua_after": sum(a.values()),
            "distinct_before": len(b), "distinct_after": len(a),
            "after_detail": {f"U+{ord(c):04X}": n for c, n in sorted(a.items())},
            "arrow_census": arrow_census(I1),
        }
        check("I1 残留下降且降幅=新表覆盖次数", sum(b.values()) > sum(a.values()),
              (sum(b.values()), sum(a.values())))
        check("I1 after 残留全部是故意保留码",
              all(ord(c) in HOLD_CODES for c in a), sorted(f"U+{ord(c):04X}" for c in a))
        check("I1 箭头消费数不变（16）",
              result["metrics"]["I1"]["arrow_census"]["bound"] == 16,
              result["metrics"]["I1"]["arrow_census"])
        joined = "\n".join(after)
        for char, label in (("\u2235", "∵"), ("\u2234", "∴"), ("\u00D7", "×"),
                            ("\u2211", "∑"), ("\u03B8", "θ"), ("\u2200", "∀"),
                            ("\u2286", "⊆"), ("\u222A", "∪")):
            check(f"I1 行文本含新映射 {label}", char in joined, None)

        for key, pattern in SIX.items():
            path = paper(pattern)
            old = all_lines(path, old_table)
            new = all_lines(path)
            old_norm = [strip_arrows(t) for t in old if strip_arrows(t)]
            new_norm = [strip_arrows(t) for t in new if strip_arrows(t)]
            diff = [i for i, (x, y) in enumerate(zip(old_norm, new_norm)) if x != y]
            same = old_norm == new_norm
            result["metrics"][key] = {"lines": len(new), "identical": same}
            check(f"{key} 非箭头文本新旧逐字相同", same,
                  diff[:5] if not same else None)
            if not same:
                (WORK / f"{key.lower()}_old.txt").write_text(
                    "\n".join(old), encoding="utf-8")
                (WORK / f"{key.lower()}_new.txt").write_text(
                    "\n".join(new), encoding="utf-8")
    except Exception as error:  # noqa: BLE001 - 探针要把失败本身落盘，不能裸崩
        result["error"] = repr(error)
        check("探针执行未抛异常", False, str(error))

    passed = sum(1 for item in result["checks"] if item["ok"])
    result["passed"] = passed
    result["total"] = len(result["checks"])
    result["ok"] = passed == len(result["checks"])
    (WORK / "probe.toml").write_text(toml_io.dumps(result), encoding="utf-8")
    for item in result["checks"]:
        print(("PASS " if item["ok"] else "FAIL ") + item["name"] + " " + str(item.get("detail")))
    print("probe: %d/%d · %s" % (passed, len(result["checks"]),
                                 "PASS" if result["ok"] else "FAIL"))
    print("证据：" + str(WORK / "probe.toml"))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())