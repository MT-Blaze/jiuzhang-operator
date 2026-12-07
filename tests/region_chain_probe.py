"""自动切题题号链的真样本复核探针（合成单测之外的一层）。

对 `test_papers/` 里每份有文本层的 PDF 逐页调用生产函数
`regions._question_regions`，分两个口径各跑一遍：

* `head`：基线提交里的旧实现（默认 `git HEAD`；修复已入库后要用
  `--baseline <rev>` 指到修复前的那个提交，否则前后两列必然一样）；
* `after`：工作区现实现（修复后）。

双栏页（`twoup.detect_two_up` 判中）额外比对整块坐标指纹：分栏支路必须一字不变。
读行、取墨迹都只用 `regions` 自己的函数直接驱动 pypdfium2，**不经过
`render/pdf.py`**——那条路正在被别的改动搬进子进程，探针不跟着抖。

用法：

* `.venv/Scripts/python.exe tests/region_chain_probe.py [--baseline rev] [目录 ...]`  逐页前后对比；
* `... --first-page <目录>`  扫目录里每份 PDF 的首页题号链（定位问题样本）；
* `... --heads <pdf> <页码>`  逐行打出该页的题号判定，看清差在哪一行。
"""

from __future__ import annotations

import hashlib
import importlib
import json
import subprocess
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tests import editor_v2_support  # noqa: E402,F401  (把插件后端挂到 app.core.*)

from app.core.ingest.render import furniture, regions, twoup  # noqa: E402
from app.core.ingest.render.common import MAX_PAGES, PDF_RENDER_DPI  # noqa: E402

try:
    import pypdfium2 as _pdfium
except Exception:  # noqa: BLE001 - 没装渲染器就当没样本可看
    _pdfium = None

PDF_DIR = ROOT / "test_papers"
_REL = "src/org.jiuzhang.editor/backend/ingest/render/regions.py"
# 对比基线：默认 HEAD。修复一旦入库，HEAD 里就已经是修好的版本，此时要指着
# 修复前的提交复跑（--baseline <rev>），否则前后两列必然一模一样。
_BASELINE = "HEAD"
# 文本层「有字」的下限：与 pdf.py 的体检同一口径（少于此按无文本层跳过）。
_TEXT_FLOOR = 20


def _head_source() -> str:
    """`git HEAD` 里的 regions.py 源码（修复前那一份）。"""
    repo = editor_v2_support.plugin_dir().parents[1]
    done = subprocess.run(["git", "-C", str(repo), "show", _BASELINE + ":" + _REL],
                          capture_output=True, text=True, check=True,
                          encoding="utf-8")
    return done.stdout


def _load_head_module() -> types.ModuleType:
    module = types.ModuleType("_regions_head")
    module.__package__ = "app.core.ingest.render"
    module.__file__ = "<git:" + _BASELINE + ":" + _REL + ">"
    sys.modules["_regions_head"] = module
    exec(compile(_head_source(), module.__file__, "exec"), module.__dict__)
    return module


def _call(module: types.ModuleType, lines, width, height, pixel_width, pixel_height, *,
          ink_rows, first_page):
    """按指定实现调用；双栏支路里 `twoup` 只认包的 `regions` 属性，调完立刻还原。"""
    package = importlib.import_module("app.core.ingest.render")
    real = sys.modules["app.core.ingest.render.regions"]
    sys.modules["app.core.ingest.render.regions"] = module
    setattr(package, "regions", module)
    try:
        return module._question_regions(
            lines, width, height, pixel_width, pixel_height,
            ink_rows=ink_rows, first_page=first_page)
    finally:
        sys.modules["app.core.ingest.render.regions"] = real
        setattr(package, "regions", real)


def _page_facts(path: Path):
    """一份 PDF → (逐页事实, 逐页剥过页眉页脚的行清单)。开不了就交 None。"""
    if _pdfium is None:
        return None
    try:
        document = _pdfium.PdfDocument(path.read_bytes())
    except Exception:  # noqa: BLE001 - 打不开就当没有文本层
        return None
    facts = []
    try:
        for index in range(min(len(document), MAX_PAGES)):
            page = document[index]
            try:
                width, height = (float(value) for value in page.get_size())
                lines = regions._pdf_text_lines(page)
                bitmap = page.render(scale=PDF_RENDER_DPI / 72.0)
                try:
                    raw = bytes(bitmap.buffer)
                    pixel_width = int(bitmap.width)
                    pixel_height = int(bitmap.height)
                    ink = regions._ink_rows(raw, pixel_width, pixel_height,
                                            int(bitmap.stride), int(bitmap.n_channels))
                finally:
                    bitmap.close()
            except Exception:  # noqa: BLE001 - 单页坏了不影响别的页
                continue
            facts.append({"page": index + 1, "width": width, "height": height,
                          "lines": lines, "ink": ink, "pixel_width": pixel_width,
                          "pixel_height": pixel_height})
    finally:
        document.close()
    if not facts:
        return None
    kept = furniture.filter_pages([{"height": fact["height"], "lines": fact["lines"]}
                                   for fact in facts])
    return facts, kept


def _chains(out) -> str:
    return ",".join(str(region.get("no")) for region in out)


def _digest(out) -> str:
    """整块清单的指纹：题号、坐标、标签、题干全算在内，用于证明「一字未动」。"""
    raw = json.dumps(out, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]


def _text_chars(facts) -> int:
    return sum(len(str(line.get("text") or ""))
               for fact in facts for line in fact["lines"])


def _find_first_page(folder: Path) -> int:
    """扫一个目录里每份 PDF 的首页题号链（定位问题样本用）。"""
    head = _load_head_module()
    for path in sorted(folder.glob("*.pdf")):
        bundle = _page_facts(path)
        if bundle is None:
            continue
        facts, kept = bundle
        fact = facts[0]
        out = _call(head, kept[0], fact["width"], fact["height"],
                    fact["pixel_width"], fact["pixel_height"],
                    ink_rows=fact["ink"], first_page=True)
        print(_chains(out).ljust(28) + path.name)


def _dump_heads(pdf: Path, page_no: int) -> int:
    """逐行打出某页的题号判定：旧正则旧链 vs 现正则，看清楚差在哪一行。"""
    head = _load_head_module()
    bundle = _page_facts(pdf)
    if bundle is None:
        print("打不开：" + str(pdf))
        return 1
    facts, kept = bundle
    fact = facts[page_no - 1]
    lines = kept[page_no - 1]
    args = dict(ink_rows=fact["ink"], first_page=page_no == 1)
    out_old = _call(head, lines, fact["width"], fact["height"],
                    fact["pixel_width"], fact["pixel_height"], **args)
    saved = regions._PDF_HEAD
    regions._PDF_HEAD = head._PDF_HEAD
    try:
        out_main = _call(regions, lines, fact["width"], fact["height"],
                         fact["pixel_width"], fact["pixel_height"], **args)
    finally:
        regions._PDF_HEAD = saved
    print("old chain=[" + _chains(out_old) + "]  now chain=[" + _chains(out_main) + "]")
    for index, line in enumerate(lines):
        text = str(line.get("text") or "")
        old_hit = bool(head._PDF_HEAD.match(text))
        new_hit = bool(regions._PDF_HEAD.match(text))
        if not (old_hit or new_hit):
            continue
        mark = "   <== 旧认新不认" if (old_hit and not new_hit) else ""
        print(str(index).rjust(3) + " top=" + str(round(line["top"], 1)).rjust(7)
              + " old=" + str(int(old_hit)) + " new=" + str(int(new_hit))
              + " " + repr(text[:48]) + mark)
    return 0


def main(dirs=None) -> int:
    head = _load_head_module()
    old_head_re = head._PDF_HEAD
    total_pages = 0
    changed_pages = 0
    shrank_pages = []
    two_up_pages = 0
    two_up_drift = []
    scanned_docs = 0

    folder_of = [Path(item) for item in (dirs or [PDF_DIR])]
    for path in [item for folder in folder_of for item in sorted(folder.glob("*.pdf"))]:
        bundle = _page_facts(path)
        if bundle is None:
            print("# 打不开：" + path.name)
            continue
        facts, kept = bundle
        chars = _text_chars(facts)
        if chars < _TEXT_FLOOR:
            print("# 跳过（无文本层）：" + path.name)
            continue
        scanned_docs += 1
        print()
        print("=== " + path.name + "  pages=" + str(len(facts))
              + " text_chars=" + str(chars))
        for index, fact in enumerate(facts):
            lines = kept[index]
            args = dict(ink_rows=fact["ink"], first_page=index == 0)
            before = _call(head, lines, fact["width"], fact["height"],
                           fact["pixel_width"], fact["pixel_height"], **args)
            module = regions
            saved_re = module._PDF_HEAD
            module._PDF_HEAD = old_head_re
            try:
                with_old_re = _call(module, lines, fact["width"], fact["height"],
                                    fact["pixel_width"], fact["pixel_height"], **args)
            finally:
                module._PDF_HEAD = saved_re
            after = _call(module, lines, fact["width"], fact["height"],
                          fact["pixel_width"], fact["pixel_height"], **args)

            total_pages += 1
            split = twoup.detect_two_up(lines, fact["width"])
            tag = "2UP" if split is not None else "   "
            chain_b = _chains(before)
            chain_r = _chains(with_old_re)
            chain_a = _chains(after)
            if split is not None:
                two_up_pages += 1
                if before != after:
                    two_up_drift.append(path.name + " p" + str(fact["page"]))
            if len(after) < len(before):
                shrank_pages.append(path.name + " p" + str(fact["page"])
                                    + ": [" + chain_b + "] -> [" + chain_a + "]")
            digest_before = _digest(before)
            digest_after = _digest(after)
            prefix = "  p" + str(fact["page"]).rjust(2) + " [" + tag + "] "
            if chain_b != chain_a or chain_b != chain_r:
                changed_pages += 1
                print(prefix + "before=[" + chain_b + "] old-re=[" + chain_r
                      + "] after=[" + chain_a + "]  <-- CHANGED  sha "
                      + digest_before + " -> " + digest_after)
            else:
                suffix = ("  sha " + digest_before
                          + (" (identical)" if digest_before == digest_after
                             else " (BOX DRIFT!)")
                          if split is not None else "")
                print(prefix + "before=[" + chain_b + "]  unchanged" + suffix)

    print()
    print("================ 汇总（基线=" + _BASELINE + "）================")
    print("PDF 份数=" + str(scanned_docs) + "  页数=" + str(total_pages)
          + "  双栏页=" + str(two_up_pages) + "  题号链有变化的页=" + str(changed_pages))
    print("题号变少的页=" + str(len(shrank_pages)) + "  " + str(shrank_pages))
    print("双栏页整块坐标有漂移=" + str(len(two_up_drift)) + "  " + str(two_up_drift))
    return 0


if __name__ == "__main__":
    _argv = list(sys.argv[1:])
    if "--baseline" in _argv:
        _at = _argv.index("--baseline")
        _BASELINE = _argv[_at + 1]
        del _argv[_at:_at + 2]
    if len(_argv) > 1 and _argv[0] == "--first-page":
        _find_first_page(Path(_argv[1]))
        raise SystemExit(0)
    if len(_argv) > 2 and _argv[0] == "--heads":
        raise SystemExit(_dump_heads(Path(_argv[1]), int(_argv[2])))
    raise SystemExit(main(_argv or None))
