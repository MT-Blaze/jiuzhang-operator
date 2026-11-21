"""行内位图公式原位回填（#INLINE-BACKFILL）：识别出的 LaTeX → 题干缝位。

刀 B 把行内公式位图枚举进裁图清单，但识别出的 LaTeX 没有文字锚点，只能落
「公式待核」。这里用图的页内坐标找中心所落文字行，在该行字符 x 序里取左右
邻字之间的插入缝，把 ``$latex$`` 原位插进题干对应行；置信闸（行文本非空、
缝唯一、图不压字、间隙与图宽相容、归一前后缝位一致、题干行唯一命中）任一
不满足即保留旧「公式待核」行为，显性不静默。

可整块下架：``ENABLE_INLINE_BACKFILL`` 置 False 即回旧行为；删除本文件并
还原 formula.run_combo 两处接线、router._combo_fill 摘要段、route.ledger_stats
回填段与 regions._pdf_text_lines 的 want_boxes 参数即可。
"""

from __future__ import annotations

from typing import Any

from app.core.content import scan_text
from app.core.ingest.recognize.inline_formula_images import ADJACENT_GAP_PT, CROP_DPI

# 一处开关：False 即整体回退「只落公式待核」旧行为。
ENABLE_INLINE_BACKFILL = True


def find_gap(line: dict[str, Any],
             image: tuple[float, float, float, float]) -> tuple[int, int] | None:
    """一行文字＋行内图框（PDF 点）→ 插入缝 (起, 止)；置信不足交 None。

    缝取左邻字（右缘 ≤ 图左）与右邻字（左缘 ≥ 图右）之间：两侧间隙合计
    不超过两倍邻接阈值才算与图宽相容；任何字压图、邻字边缘并列（缝不唯一）、
    缝里夹着可读字，都判不可回填。
    """
    text = str(line.get("text") or "")
    boxes = line.get("char_boxes") or []
    if not text or not boxes:
        return None
    img_left, img_bottom, img_right, img_top = image
    center_y = (img_bottom + img_top) / 2
    if not (line["bottom"] <= center_y <= line["top"]):
        return None
    if img_right <= img_left:
        return None
    for _start, _end, left, right in boxes:
        if left < img_right and right > img_left:
            return None
    left_edge = right_edge = None
    left_at = right_at = 0
    left_tie = right_tie = False
    for start, end, left, right in boxes:
        if right <= img_left:
            if left_edge is None or right > left_edge:
                left_edge, left_at, left_tie = right, end, False
            elif right == left_edge and end != left_at:
                left_tie = True
        if left >= img_right:
            if right_edge is None or left < right_edge:
                right_edge, right_at, right_tie = left, start, False
            elif left == right_edge and start != right_at:
                right_tie = True
    if left_edge is None or right_edge is None or left_tie or right_tie:
        return None
    if (img_left - left_edge) + (right_edge - img_right) > 2 * ADJACENT_GAP_PT:
        return None
    if left_at > right_at or text[left_at:right_at].strip():
        return None
    return left_at, right_at


def fill_line(line_text: str, inserts: list[tuple[int, int, str]]) -> str | None:
    """同一行多处缝位按 x 序一次插完；归一跨缝或缝位重叠交 None。

    题干里的行已经 scan_text 归一（强数学串包 $），这里用同一归一函数推
    缝位前后的映射：前缀/后缀归一结果必须仍是整行归一结果的首尾，否则说明
    数学串跨缝，宁可不插。
    """
    transformed = scan_text._line_to_latex(line_text)
    mapped: list[tuple[int, int, str]] = []
    for start, end, latex in sorted(inserts, key=lambda item: item[0]):
        latex = str(latex or "").strip()
        if not latex or "$" in latex or start > end:
            return None
        prefix = scan_text._line_to_latex(line_text[:start])
        suffix = scan_text._line_to_latex(line_text[end:])
        if not transformed.startswith(prefix) or not transformed.endswith(suffix):
            return None
        lo, hi = len(prefix), len(transformed) - len(suffix)
        if hi < lo or transformed[lo:hi].strip():
            return None
        mapped.append((lo, hi, latex))
    pieces: list[str] = []
    cursor = 0
    for lo, hi, latex in mapped:
        if lo < cursor:
            return None
        pieces.append(transformed[cursor:lo])
        pieces.append(" $%s$ " % latex if hi > lo else "$%s$" % latex)
        cursor = hi
    pieces.append(transformed[cursor:])
    return "".join(pieces)


def backfill_stem(stem: str, fills: list[dict[str, Any]]) -> tuple[str, int]:
    """题干＋按行分组的缝位 → (新题干, 回填处数)；行命中不唯一整行放弃。

    题干行与原始行按同一归一函数对齐（首行题号已被解析剥掉，两种形态都认）；
    命中 0 条或多条都不插，绝不猜位置。
    """
    stem_lines = str(stem or "").split("\n")
    filled = 0
    for group in fills:
        line_text = str(group.get("line_text") or "")
        inserts = list(group.get("inserts") or [])
        if not line_text or not inserts:
            continue
        new_line = fill_line(line_text, inserts)
        if new_line is None:
            continue
        old_line = scan_text._line_to_latex(line_text)
        targets = {old_line.strip(), scan_text._strip_number(old_line).strip()}
        hits = [index for index, line in enumerate(stem_lines)
                if line.strip() in targets]
        if len(hits) != 1:
            continue
        index = hits[0]
        matched = stem_lines[index]
        lead = matched[:len(matched) - len(matched.lstrip())]
        trail = matched[len(matched.rstrip()):]
        if matched.strip() != old_line.strip():
            new_line = scan_text._strip_number(new_line)
        stem_lines[index] = lead + new_line + trail
        filled += len(inserts)
    return "\n".join(stem_lines), filled


def anchor_spans(item: dict[str, Any], page_images: list[dict[str, Any]],
                 pdf_bytes: bytes, spans: list[dict[str, Any]]) -> list[dict[str, Any] | None]:
    """逐 span 找锚点：题图像素 bbox 换回 PDF 点，交 find_gap；与入参对齐。"""
    from app.core.ingest.render.regions import _pdf_text_lines

    pending_id = str(item.get("id") or "")
    region = entry = None
    for page in page_images or []:
        for candidate in page.get("regions") or []:
            if (isinstance(candidate, dict)
                    and str(candidate.get("pending_id") or "") == pending_id):
                region, entry = candidate, page
                break
        if region is not None:
            break
    if region is None or not pdf_bytes or not spans:
        return [None] * len(spans)
    import pypdfium2

    document = page = None
    try:
        page_no = int(entry.get("page") or 0)
        pixel_width = float(entry.get("width") or 0)
        pixel_height = float(entry.get("height") or 0)
        if pixel_width <= 0 or pixel_height <= 0:
            return [None] * len(spans)
        document = pypdfium2.PdfDocument(pdf_bytes)
        page = document[page_no - 1]
        page_width, page_height = (float(value) for value in page.get_size())
        lines = _pdf_text_lines(page, want_boxes=True)
        scale_x = page_width / pixel_width
        scale_y = page_height / pixel_height
        origin_x = float(region.get("x") or 0) * scale_x
        origin_y = float(region.get("y") or 0) * scale_y
        factor = CROP_DPI / 72.0
        anchors: list[dict[str, Any] | None] = []
        for span in spans:
            page_box = span.get("page_box")
            if isinstance(page_box, (list, tuple)) and len(page_box) == 4:
                left, bottom, right, top = (float(value) for value in page_box)
            else:
                bbox = span.get("bbox")
                if not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
                    anchors.append(None)
                    continue
                left = origin_x + float(bbox[0]) / factor
                top = page_height - origin_y - float(bbox[1]) / factor
                right = left + float(bbox[2]) / factor
                bottom = top - float(bbox[3]) / factor
            center_y = (bottom + top) / 2
            anchor = None
            for line in lines:
                if line["bottom"] <= center_y <= line["top"]:
                    gap = find_gap(line, (left, bottom, right, top))
                    if gap is not None:
                        anchor = {"line_text": line["text"],
                                  "start": gap[0], "end": gap[1]}
                    break
            anchors.append(anchor)
        return anchors
    except Exception:  # noqa: BLE001 - 坐标探不到只影响这一题，保留待核
        return [None] * len(spans)
    finally:
        if page is not None:
            page.close()
        if document is not None:
            document.close()


def apply(stem: str, pairs: list[tuple[dict[str, Any], str]],
          item: dict[str, Any], page_images: list[dict[str, Any]],
          pdf_bytes: bytes) -> tuple[str, int]:
    """(span, latex) 清单 → 锚点判定＋按行分组＋一次回填；失败处数不计。"""
    anchors = anchor_spans(item, page_images, pdf_bytes,
                           [span for span, _latex in pairs])
    groups: dict[str, list[tuple[int, int, str]]] = {}
    for (_span, latex), anchor in zip(pairs, anchors):
        latex = str(latex or "").strip()
        if anchor is None or not latex or "$" in latex:
            continue
        groups.setdefault(anchor["line_text"], []).append(
            (anchor["start"], anchor["end"], latex))
    fills = [{"line_text": text, "inserts": inserts}
             for text, inserts in groups.items()]
    return backfill_stem(stem, fills)