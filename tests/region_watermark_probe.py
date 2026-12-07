"""水印行不许替题头「抬轿」：真样本逐页前后对比探针（#WM-HEAD）。

背景：第 1 页常有斜排的「龙考网」水印，PDFium 把整段水印读成**一条很高的
文本行**（纵向跨半页）。`_question_regions` 里「同视觉行取最高 top」只按纵向
重叠判同行，水印于是被当成题头上沿，Q3/Q4/Q5 的 y 一起被拉到 831。

本探针把 `test_papers/` 与 `data/pending_sources/` 里**有文本层**的 PDF 逐页
各跑两遍：

* `head`：基线提交（默认 `git HEAD`，即修复前那一份）；
* `now`：工作区现实现（修复后）。

逐页比对题号链、块数、每块 y 位移与「框重叠对数」，并单列 B-001 第 1 页的
Q3/Q4/Q5。判据（任一不满足即 rc=1）：

1. 题号链不许任何一页变短；
2. 块数不许任何一页变少；
3. y 只许变大（往下收），不许变小；
4. 框重叠对数不许变多；
5. 双栏页整块坐标指纹必须一字不变。

用法：`.venv/Scripts/python.exe tests/region_watermark_probe.py [--baseline rev] [目录 ...]`
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tests import editor_v2_support  # noqa: E402,F401  (把插件后端挂到 app.core.*)
from tests import region_chain_probe as probe  # noqa: E402

from app.core.ingest.render import twoup  # noqa: E402

# B-001（大庆实验 2023-2024）第 1 页：水印把 Q3/Q4/Q5 拉到 831 的那一页。
B001_PDF = ROOT / "data" / "pending_sources" / (
    "20261207-082321_15c610_数学_大庆实验中学2023-2024学年高一上学期10月"
    "阶段性考试试题_含答案详解_.pdf")
B001_PAGE = 1


def _overlap_pairs(out: list[dict]) -> int:
    """框两两重叠的对数（x 与 y 都相交才算，留 0.5px 容差躲开像素抖动）。"""
    pairs = 0
    for index, first in enumerate(out):
        for second in out[index + 1:]:
            dy = min(first["y"] + first["h"], second["y"] + second["h"]) - max(
                first["y"], second["y"])
            dx = min(first["x"] + first["w"], second["x"] + second["w"]) - max(
                first["x"], second["x"])
            if dy > 0.5 and dx > 0.5:
                pairs += 1
    return pairs


def _moves(before: list[dict], after: list[dict]) -> list[tuple[int, float]]:
    """同号块的 y 位移（after - before，正数＝往下收）。"""
    if len(before) != len(after):
        return []
    moved = []
    for old, new in zip(before, after):
        if old["no"] != new["no"]:
            return []
        delta = new["y"] - old["y"]
        if abs(delta) > 0.05:
            moved.append((new["no"], round(delta, 1)))
    return moved


def _fmt(items: list[tuple[int, float]]) -> str:
    return " ".join("Q%d%+.1f" % pair for pair in items)


def main(folders) -> int:
    head = probe._load_head_module()
    table: list[str] = []
    b001: tuple[list[dict], list[dict]] | None = None
    totals = {"pdf": 0, "page": 0, "two_up": 0, "chain_changed": 0,
              "count_shrank": 0, "moved": 0, "new_overlap": 0,
              "lost_overlap": 0, "two_up_drift": 0}
    failures: list[str] = []

    paths = [item for folder in folders for item in sorted(folder.glob("*.pdf"))]
    for path in paths:
        bundle = probe._page_facts(path)
        if bundle is None:
            print("# 打不开：" + path.name)
            continue
        facts, kept = bundle
        chars = probe._text_chars(facts)
        if chars < probe._TEXT_FLOOR:
            print("# 跳过（无文本层）：" + path.name)
            continue
        totals["pdf"] += 1
        print()
        print("=== " + path.name + "  pages=" + str(len(facts))
              + " text_chars=" + str(chars))
        for index, fact in enumerate(facts):
            lines = kept[index]
            args = dict(ink_rows=fact["ink"], first_page=index == 0)
            before = probe._call(head, lines, fact["width"], fact["height"],
                                 fact["pixel_width"], fact["pixel_height"], **args)
            after = probe._call(probe.regions, lines, fact["width"], fact["height"],
                                fact["pixel_width"], fact["pixel_height"], **args)
            totals["page"] += 1
            split = twoup.detect_two_up(lines, fact["width"])
            two_up = split is not None
            if two_up:
                totals["two_up"] += 1
            chain_before = [region["no"] for region in before]
            chain_after = [region["no"] for region in after]
            moves = _moves(before, after)
            overlaps_before = _overlap_pairs(before)
            overlaps_after = _overlap_pairs(after)
            prefix = "  p" + str(fact["page"]).rjust(2) + (" [2UP] " if two_up else "       ")

            changed = (chain_before != chain_after or len(before) != len(after)
                       or bool(moves) or overlaps_before != overlaps_after)
            if changed:
                if chain_before != chain_after:
                    totals["chain_changed"] += 1
                    failures.append(path.name + " p" + str(fact["page"])
                                    + " 题号链变化 " + str(chain_before)
                                    + " -> " + str(chain_after))
                if len(after) < len(before):
                    totals["count_shrank"] += 1
                    failures.append(path.name + " p" + str(fact["page"]) + " 块数变少")
                if moves:
                    totals["moved"] += 1
                    if any(delta < 0 for _, delta in moves):
                        failures.append(path.name + " p" + str(fact["page"])
                                        + " 出现 y 变小（往上扩）：" + _fmt(moves))
                if overlaps_after > overlaps_before:
                    totals["new_overlap"] += 1
                    failures.append(path.name + " p" + str(fact["page"])
                                    + " 新增框重叠 " + str(overlaps_before)
                                    + " -> " + str(overlaps_after))
                if overlaps_after < overlaps_before:
                    totals["lost_overlap"] += 1
                table.append(prefix + "n=" + str(len(before)) + "->" + str(len(after))
                             + " chain=" + ",".join(map(str, chain_after))
                             + " overlap=" + str(overlaps_before) + "->"
                             + str(overlaps_after) + "  " + _fmt(moves))
                print(table[-1])
            elif two_up:
                same = probe._digest(before) == probe._digest(after)
                if not same:
                    totals["two_up_drift"] += 1
                    failures.append(path.name + " p" + str(fact["page"]) + " 双栏页坐标漂移")
                print(prefix + "n=" + str(len(after)) + " chain="
                      + ",".join(map(str, chain_after)) + " 双栏坐标"
                      + ("一字未动" if same else "漂移"))

            if path == B001_PDF and fact["page"] == B001_PAGE:
                b001 = (before, after)

    print()
    if b001 is None:
        print("!! 没拿到 B-001 第 1 页（" + str(B001_PDF) + "）")
        failures.append("B-001 第 1 页缺失，无法复核")
    else:
        print("=== B-001 第 1 页 ===")
        for old, new in zip(*b001):
            print("  Q" + str(old["no"]).ljust(2)
                  + " y " + str(old["y"]).rjust(7) + " -> " + str(new["y"]).rjust(7)
                  + "   h " + str(old["h"]).rjust(7) + " -> " + str(new["h"]).rjust(7)
                  + "   label " + repr(new["label"][:24]))
        overlaps_before = _overlap_pairs(b001[0])
        overlaps_after = _overlap_pairs(b001[1])
        print("  框重叠对数 " + str(overlaps_before) + " -> " + str(overlaps_after))
        head_tops = [region["y"] for region in b001[1] if region["no"] in (3, 4, 5)]
        if len(head_tops) != 3 or len(set(head_tops)) != 3:
            failures.append("B-001 p1 的 Q3/Q4/Q5 仍共用同一个 y：" + str(head_tops))
        if overlaps_after > overlaps_before:
            failures.append("B-001 p1 框重叠变多")

    print()
    print("================ 汇总（基线=" + probe._BASELINE + "）================")
    print("PDF 份数=" + str(totals["pdf"]) + "  页数=" + str(totals["page"])
          + "  双栏页=" + str(totals["two_up"])
          + "  双栏坐标漂移=" + str(totals["two_up_drift"]))
    print("题号链有变化的页=" + str(totals["chain_changed"])
          + "  块数变少的页=" + str(totals["count_shrank"]))
    print("y 有位移的页=" + str(totals["moved"])
          + "  新增重叠的页=" + str(totals["new_overlap"])
          + "  重叠减少的页=" + str(totals["lost_overlap"]))
    print("判据 " + ("PASS" if not failures else "FAIL(" + str(len(failures)) + ")"))
    for line in failures:
        print("  - " + line)
    return 0 if not failures else 1


if __name__ == "__main__":
    _argv = list(sys.argv[1:])
    if "--baseline" in _argv:
        _at = _argv.index("--baseline")
        probe._BASELINE = _argv[_at + 1]
        del _argv[_at:_at + 2]
    _folders = ([Path(item) for item in _argv]
                or [probe.PDF_DIR, ROOT / "data" / "pending_sources"])
    raise SystemExit(main(_folders))
