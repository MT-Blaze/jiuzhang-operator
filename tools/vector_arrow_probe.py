# -*- coding: utf-8 -*-
"""向量箭头几何绑定真卷探针（#VECTOR-ARROW-01）：只读 test_papers 三卷。

走 regions 文本行出口，验四件事：
1. I3 p1 出 ``$\\vec{a}$``/``$\\vec{b}$``，A2 p3 出 ``$\\overrightarrow{AC}$``/
   ``$\\overrightarrow{AD}$``，I1 p1 出 CO/OD 双字母箭头；
2. 三个目标页文本行零 F072/F075 残留；
3. 把绑定层临时关掉就是旧行为：新旧文本各自剥掉箭头与包装后非空白字符
   逐字相同（刀 A 已映射符号一个不许变；箭头旁零宽空格按设计被吞）；
4. 包装文本活着穿过写库清洗。

用法：``.venv/Scripts/python.exe tools/vector_arrow_probe.py <tag>``
隔离：JZO_DATA_DIR 指到证据目录下的临时 data，试卷只读。
"""

from __future__ import annotations

import os
import re
import sys
import time
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

TAG = sys.argv[1] if len(sys.argv) > 1 else time.strftime("%Y%m%d-%H%M%S")
WORK = ROOT / ".system_generated" / "vector-arrow-fix" / TAG
WORK.mkdir(parents=True, exist_ok=True)
os.environ["JZO_DATA_DIR"] = str(WORK / "data")

import pypdfium2 as pdfium  # noqa: E402

from app.core import toml_io  # noqa: E402
from app.core.content import pua_symbols  # noqa: E402
from app.core.content.latex_style_dict import clean_for_write  # noqa: E402
from app.core.ingest.render import regions  # noqa: E402

PAPERS = {
    "I3": (ROOT / "test_papers" / "I3_考试试题(2)(1).pdf", 0),
    "A2": (ROOT / "test_papers" / "A2_【数学】2025届湖北省武汉市第二中学高三下学期模拟考试试卷（含答案）【微信搜_龙考网查看更多】.pdf", 2),
    "I1": (ROOT / "test_papers" / "I1_【数学】吉林省吉林市普通中学2024-2025学年高三上学期二模试题+答案.pdf", 0),
}
_WRAP = re.compile(r"\$\\(?:vec|overrightarrow)\{([^{}]*)\}\$")
_ARROW_CHARS = "\uf072\uf075"


def norm(text: str) -> str:
    # 箭头旁的零宽排版空格按设计被吞，空白允许变；非空白字符必须逐字不变。
    return re.sub(r"\s+", "", text)


def strip_old(text: str) -> str:
    return norm(text.translate({ord(c): None for c in _ARROW_CHARS}))


def strip_new(text: str) -> str:
    return norm(_WRAP.sub(r"\1", text))


def page_lines(page) -> list[str]:
    return [line["text"] for line in regions._pdf_text_lines(page)]


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):
        pass
    result: dict = {"tag": TAG, "checks": [], "metrics": {}}

    def check(name: str, ok: bool, detail=None) -> None:
        result["checks"].append({"name": name, "ok": bool(ok), "detail": detail})

    try:
        target_lines: dict[str, list[str]] = {}
        for key, (path, page_no) in PAPERS.items():
            doc = pdfium.PdfDocument(str(path))
            target_lines[key] = page_lines(doc[page_no])
            (WORK / f"{key.lower()}_p{page_no + 1}_lines.txt").write_text(
                "\n".join(target_lines[key]), encoding="utf-8")

            diff_pages = []
            census = {"pages": len(doc), "heads_total": 0, "heads_bound": 0,
                      "shafts_residual": 0, "heads_residual": 0}
            for pno in range(len(doc)):
                page = doc[pno]
                new = page_lines(page)
                with mock.patch.object(pua_symbols, "bind_vector_arrows",
                                       return_value=({}, set())):
                    old = page_lines(page)
                old_norm = [strip_old(t) for t in old if strip_old(t)]
                new_norm = [strip_new(t) for t in new if strip_new(t)]
                if old_norm != new_norm:
                    diff_pages.append(pno + 1)
                textpage = page.get_textpage()
                items = pua_symbols.page_chars(textpage, textpage.count_chars())
                textpage.close()
                _, skip = pua_symbols.bind_vector_arrows(items)
                heads = [i for i, (c, b, f) in enumerate(items)
                         if c == "\uf072" and pua_symbols._arrow_family(f)]
                shafts = [i for i, (c, b, f) in enumerate(items)
                          if c == "\uf075" and pua_symbols._arrow_family(f)]
                census["heads_total"] += len(heads)
                census["heads_bound"] += sum(1 for i in heads if i in skip)
                census["heads_residual"] += sum(1 for i in heads if i not in skip)
                census["shafts_residual"] += sum(1 for i in shafts if i not in skip)
            doc.close()
            result["metrics"][key] = census
            check(f"{key} 全卷剥箭头后非空白字符逐字相同", not diff_pages, diff_pages)
            check(f"{key} 全卷有箭头被绑定", census["heads_bound"] > 0, census)

        i3 = "\n".join(target_lines["I3"])
        check("I3 p1 含 $\\vec{a}$ 与 $\\vec{b}$",
              "$\\vec{a}$" in i3 and "$\\vec{b}$" in i3,
              [t for t in target_lines["I3"] if "\\vec" in t])
        a2 = "\n".join(target_lines["A2"])
        check("A2 p3 含 $\\overrightarrow{AC}$ 与 $\\overrightarrow{AD}$",
              "$\\overrightarrow{AC}$" in a2 and "$\\overrightarrow{AD}$" in a2,
              [t for t in target_lines["A2"] if "\\overrightarrow" in t])
        i1 = "\n".join(target_lines["I1"])
        check("I1 p1 含 CO/OD 双字母箭头",
              "$\\overrightarrow{CO}$" in i1 and "$\\overrightarrow{OD}$" in i1,
              [t for t in target_lines["I1"] if "\\overrightarrow" in t])
        for key, lines in target_lines.items():
            residual = [t for t in lines if any(c in t for c in _ARROW_CHARS)]
            check(f"{key} 目标页零 F072/F075 残留", not residual, residual)
        check("I3 p1 刀A符号仍在（⊥ 与 −）",
              "\u22a5" in i3 and "\u2212" in i3, None)

        washed = []
        for key, lines in target_lines.items():
            for text in lines:
                if "\\vec" in text or "\\overrightarrow" in text:
                    once = clean_for_write(text)
                    if once["text"] != text or clean_for_write(once["text"])["text"] != text:
                        washed.append((key, text))
        check("包装文本穿过写库清洗逐字不变且幂等", not washed, washed)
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