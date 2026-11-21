# -*- coding: utf-8 -*-
"""#PUA-STRUCT 真卷只读探针：四卷结构码 before/after 残量与无码卷不变量。

ON = 结构层打开（默认），OFF = pua_structure.ENABLE_PUA_STRUCTURE=False。
走生产出口 regions._pdf_text_lines，只读 test_papers；JZO_DATA_DIR 隔离到
证据目录。产物：probe.toml ＋ 各卷 before/after 行文本。
"""
from __future__ import annotations

import os
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / ".system_generated" / "pua-struct-fix" / "run1"
os.environ.setdefault("JZO_DATA_DIR", str(OUT.parent / "data"))
sys.path.insert(0, str(ROOT))

import pypdfium2 as pdfium  # noqa: E402

from app.core import toml_io  # noqa: E402
from app.core.content import pua_structure  # noqa: E402
from app.core.ingest.render import regions  # noqa: E402

PAPERS = {
    "I1": "I1_*.pdf",
    "A2": "A2_*.pdf",
    "A3": "A3_*.pdf",
    "I2": "I2_*.pdf",
}
# 本卡应被结构层消费的码（before 有、after 必须为 0）。必须按卷登记：
# F0EE 在 I1（SymbolMT）与 A2（KingsoftSign）是暂缓拆件，只有 PMExtra 的
# F0EE 才是完整括号；混在一起会把暂缓误判成漏消费。
HANDLED_BY_PAPER = {
    "I1": {0xF0D9},
    "A2": set(),
    "A3": {0xF026, 0xF0DC, 0xF027, 0xF0CB, 0xF0E4, 0xF0EE},
    "I2": {0xF026, 0xF029, 0xF097, 0xF099, 0xF0E4, 0xF0EE},
}
# 无目标码或只含暂缓码的卷：ON/OFF 行文本必须逐字相同。
INVARIANT = ("A2", "I3", "C3")
INVARIANT_PAPERS = {"I3": "I3_*.pdf", "C3": "C3_*.pdf"}
WRAPPERS = ("$\\hat{", "$\\widehat{", "$\\overline{",
            "$\\vec{", "$\\overrightarrow{")


def pua_count(text: str) -> Counter:
    return Counter(ord(char) for char in text
                   if len(char) == 1 and 0xF000 <= ord(char) <= 0xF0FF)


def scan(key: str, path: Path) -> dict:
    doc = pdfium.PdfDocument(str(path))
    counts: Counter = Counter()
    wrappers: Counter = Counter()
    texts: list[str] = []
    for pno in range(len(doc)):
        page = doc[pno]
        lines = regions._pdf_text_lines(page)
        for line in lines:
            texts.append(line["text"])
            counts.update(pua_count(line["text"]))
            for mark in WRAPPERS:
                wrappers[mark] += line["text"].count(mark)
        page.close()
    pages = len(doc)
    doc.close()
    return {"pages": pages, "counts": counts, "wrappers": wrappers, "texts": texts}


def with_switch(enabled: bool, key: str, path: Path) -> dict:
    old = pua_structure.ENABLE_PUA_STRUCTURE
    pua_structure.ENABLE_PUA_STRUCTURE = enabled
    try:
        return scan(key, path)
    finally:
        pua_structure.ENABLE_PUA_STRUCTURE = old


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    OUT.mkdir(parents=True, exist_ok=True)
    report: dict = {"meta": {"card": "#PUA-STRUCT",
                             "exit": "regions._pdf_text_lines",
                             "handled": {key: sorted(f"U+{c:04X}" for c in codes)
                                         for key, codes in HANDLED_BY_PAPER.items()}},
                    "papers": {}, "checks": []}
    passed = 0
    total = 0

    def check(name: str, ok: bool, detail: str) -> None:
        nonlocal passed, total
        total += 1
        passed += int(ok)
        report["checks"].append({"name": name, "ok": bool(ok), "detail": detail})
        print(("PASS " if ok else "FAIL ") + name + " | " + detail)

    paths = {key: sorted((ROOT / "test_papers").glob(pattern))[0]
             for key, pattern in {**PAPERS, **INVARIANT_PAPERS}.items()}
    # 暂缓码（括号拆件）按卷登记；after 残量码集合必须与此完全一致。
    deferred = {
        "I1": {0xF0EC, 0xF0ED, 0xF0EE, 0xF0EF},
        "A2": set(pua_structure.DEFERRED_CODES["KingsoftSign"]),
        "A3": set(pua_structure.DEFERRED_CODES["PMExtra"]),
        "I2": set(pua_structure.DEFERRED_CODES["PMExtra"]),
    }
    results: dict[str, dict] = {}
    for key in PAPERS:
        before = with_switch(False, key, paths[key])
        after = with_switch(True, key, paths[key])
        results[key] = {"before": before, "after": after}
        before_codes = {f"U+{code:04X}": n for code, n in sorted(before["counts"].items())}
        after_codes = {f"U+{code:04X}": n for code, n in sorted(after["counts"].items())}
        report["papers"][key] = {
            "pdf": str(paths[key].relative_to(ROOT)),
            "pages": after["pages"],
            "before_total": sum(before["counts"].values()),
            "after_total": sum(after["counts"].values()),
            "before_codes": before_codes,
            "after_codes": after_codes,
            "wrappers_before": dict(before["wrappers"]),
            "wrappers_after": dict(after["wrappers"]),
        }
        (OUT / f"{key}_lines_before.txt").write_text(
            "\n".join(before["texts"]), encoding="utf-8")
        (OUT / f"{key}_lines_after.txt").write_text(
            "\n".join(after["texts"]), encoding="utf-8")
        print(f"{key}: residual {sum(before['counts'].values())} -> "
              f"{sum(after['counts'].values())}")
        for code in sorted(HANDLED_BY_PAPER[key]):
            left = after["counts"].get(code, 0)
            check(f"{key} U+{code:04X} consumed", left == 0,
                  f"after={left}")
        residual_codes = set(after["counts"])
        check(f"{key} residual is only deferred pieces",
              residual_codes == deferred[key],
              "after=" + ",".join(f"U+{c:04X}" for c in sorted(residual_codes)))

    # I1 债务 59 = 帽子 13 消费 + 花括号 46 暂缓；A3/I2 的镜像与重音消费后
    # 剩余必须是暂缓拆件。逐卷给账面数字。
    expect = {
        "I1": {0xF0D9: 13},
        "A2": {},
        "A3": {0xF026: 7, 0xF0DC: 1, 0xF027: 3, 0xF0CB: 12,
               0xF0E4: 30, 0xF0EE: 18},
        "I2": {0xF026: 1, 0xF029: 5, 0xF097: 4, 0xF099: 4,
               0xF0E4: 2, 0xF0EE: 26},
    }
    for key, codes in expect.items():
        before = results[key]["before"]["counts"]
        for code, want in codes.items():
            check(f"{key} before U+{code:04X}", before.get(code, 0) == want,
                  f"before={before.get(code, 0)} want={want}")

    for key in INVARIANT:
        if key not in results:
            before = with_switch(False, key, paths[key])
            after = with_switch(True, key, paths[key])
            results[key] = {"before": before, "after": after}
        same = results[key]["before"]["texts"] == results[key]["after"]["texts"]
        report["papers"].setdefault(key, {})["invariant"] = same
        check(f"{key} ON/OFF line text invariant", same,
              f"lines={len(results[key]['after']['texts'])}")

    (OUT / "probe.toml").write_text(toml_io.dumps(report), encoding="utf-8")
    print(f"\n{passed}/{total} PASS")
    print("证据：" + str(OUT / "probe.toml"))
    return 0 if passed == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
