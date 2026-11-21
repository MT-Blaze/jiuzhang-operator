# -*- coding: utf-8 -*-
"""Kingsoft/PMExtra 私用码补刀真卷探针（#PUA-KINGSOFT）：只读 test_papers。

走 regions 文本行出口（生产管线），验四件事：
1. A2/A3/I2 残留 before/after：before = 把 38 条新条目从表里 patch 掉
   （回退原 42 条表），after = 生产表；after 残留必须全部落在各卷故意
   保留码（结构件/镜像括号/重音/箭杆），且降幅=新表覆盖次数；
2. A2 箭头层消费数不变（142）；
3. 不变量：I1/I3/C3/A1 四卷新旧文本剥掉箭头与包装后非空白字符逐字相同；
4. 新映射符号真出现在行文本里（=∠α△⋯⇒∑| 抽查）。

用法：``.venv/Scripts/python.exe tools/pua_kingsoft_probe.py <tag>``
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
WORK = ROOT / ".system_generated" / "pua-kingsoft-fix" / TAG
WORK.mkdir(parents=True, exist_ok=True)
os.environ["JZO_DATA_DIR"] = str(WORK / "data")

import pypdfium2 as pdfium  # noqa: E402

from app.core import toml_io  # noqa: E402
from app.core.content import pua_symbols  # noqa: E402
from app.core.ingest.render import regions  # noqa: E402

THREE = {"A2": "A2_*.pdf", "A3": "A3_*.pdf", "I2": "I2_*.pdf"}
FOUR = {"I1": "I1_*.pdf", "I3": "I3_*.pdf", "C3": "C3_*.pdf", "A1": "A1_*.pdf"}
# pua-kingsoft-recon/report.toml 的 38 条新增键；回退对比用。
NEW_KEYS = (
    {("KingsoftExtra", cp) for cp in (0xF04C, 0xF056)}
    | {("KingsoftSign", cp) for cp in (
        0xF024, 0xF028, 0xF029, 0xF02B, 0xF02D, 0xF03C, 0xF03D, 0xF03E,
        0xF05B, 0xF05C, 0xF05D, 0xF05E, 0xF061, 0xF062, 0xF06C, 0xF071,
        0xF07B, 0xF07D, 0xF07E, 0xF0A2, 0xF0A3, 0xF0A5, 0xF0AD, 0xF0AF,
        0xF0B0, 0xF0B3, 0xF0B4, 0xF0B9, 0xF0C7, 0xF0CC, 0xF0CE, 0xF0D0,
        0xF0D7, 0xF0DE)}
    | {("PMExtra", cp) for cp in (0xF0B1, 0xF0F4)}
)
# 各卷故意保留码（结构件/镜像/重音），与侦查报告三态结论一致。
HOLD = {
    "A2": {0xF0E6, 0xF0E7, 0xF0E8, 0xF0E9, 0xF0EA, 0xF0EB,
           0xF0EC, 0xF0ED, 0xF0EE, 0xF0EF,
           0xF0F6, 0xF0F7, 0xF0F8, 0xF0F9, 0xF0FA, 0xF0FB},
    "A3": {0xF026, 0xF027, 0xF0CB, 0xF0DC, 0xF0E0, 0xF0E1, 0xF0E2,
           0xF0E4, 0xF0E8, 0xF0E9, 0xF0EA, 0xF0EE},
    "I2": {0xF026, 0xF029, 0xF097, 0xF099, 0xF0E0, 0xF0E1, 0xF0E2,
           0xF0E4, 0xF0E8, 0xF0E9, 0xF0EA, 0xF0EE},
}
EXPECTED_DROP = {"A2": 1825, "A3": 8, "I2": 5}
EXPECTED_AFTER = {"A2": 163, "A3": 80, "I2": 51}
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


class _nullcontext:
    def __enter__(self):
        return None

    def __exit__(self, *exc):
        return False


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
        check("回退表恰为原 42 条", len(old_table) == 42, len(old_table))

        for key, pattern in THREE.items():
            path = paper(pattern)
            before = all_lines(path, old_table)
            after = all_lines(path)
            (WORK / f"{key.lower()}_lines_before.txt").write_text(
                "\n".join(before), encoding="utf-8")
            (WORK / f"{key.lower()}_lines_after.txt").write_text(
                "\n".join(after), encoding="utf-8")
            b = Counter(c for text in before for c in text if is_pua(c))
            a = Counter(c for text in after for c in text if is_pua(c))
            result["metrics"][key] = {
                "pua_before": sum(b.values()), "pua_after": sum(a.values()),
                "distinct_before": len(b), "distinct_after": len(a),
                "after_detail": {f"U+{ord(c):04X}": n for c, n in sorted(a.items())},
            }
            check(f"{key} 降幅=新表覆盖次数（{EXPECTED_DROP[key]}）",
                  sum(b.values()) - sum(a.values()) == EXPECTED_DROP[key],
                  (sum(b.values()), sum(a.values())))
            check(f"{key} after 残留数={EXPECTED_AFTER[key]}",
                  sum(a.values()) == EXPECTED_AFTER[key], sum(a.values()))
            check(f"{key} after 残留全部是故意保留码",
                  all(ord(c) in HOLD[key] for c in a),
                  sorted(f"U+{ord(c):04X}" for c in a if ord(c) not in HOLD[key]))
            joined = "\n".join(after)
            spot = {"A2": ("=", "∠", "α", "△", "⋯", "⇒", "↑", "∩"),
                    "A3": ("∑", "|"), "I2": ("∑", "|")}[key]
            for char in spot:
                check(f"{key} 行文本含新映射 {char}", char in joined, None)
        census = arrow_census(paper(THREE["A2"]))
        result["metrics"]["A2"]["arrow_census"] = census
        check("A2 箭头消费数不变（142）", census["bound"] == 142, census)

        for key, pattern in FOUR.items():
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
        print(("PASS " if item["ok"] else "FAIL ") + item["name"] + " "
              + str(item.get("detail")))
    print("probe: %d/%d · %s" % (passed, len(result["checks"]),
                                 "PASS" if result["ok"] else "FAIL"))
    print("证据：" + str(WORK / "probe.toml"))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())