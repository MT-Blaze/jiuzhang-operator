# -*- coding: utf-8 -*-
"""存量 `answer` 里的【解析】/【详解】标记收口（2026-12-08 一次性数据订正）。

背景：有一批题的 `answer` 里自带 `【解析】` / `【详解】` / `【分析】` 这类分节标记
（形如 `7 【解析】`），解析正文整段被塞进了答案格。判据：标记往后的内容**整体搬进**
`solution` 开头（不丢字），`answer` 只留标记之前的干净值；标记前是空的就把 `answer`
置空。搬完再过一遍闸门校验，最后全池复扫一遍确认没有残留。

默认只预演（不改一个字节）；真改要显式 `--apply`，改之前先把库整份备份到
`.system_generated/answer_marker_clean/` 下。

运行：
    .venv\\Scripts\\python.exe tests\\answer_marker_clean_probe.py
    .venv\\Scripts\\python.exe tests\\answer_marker_clean_probe.py --apply
"""

from __future__ import annotations

import argparse
import io
import json
import shutil
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

try:  # 录题后端已迁入插件：把模块名挂回历史路径
    from tests import editor_v2_support  # noqa: F401
except ModuleNotFoundError:
    from tests import editor_v2_support  # type: ignore # noqa: F401

from app.core.ingest import answer_extract  # noqa: E402

DEFAULT_DB = ROOT / "data" / "pending.db"
REPORT_DIR = ROOT / ".system_generated" / "answer_marker_clean"


def _dumps(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def scan(con: sqlite3.Connection) -> list[dict]:
    """全池扫一遍：`answer` 里还带标记的题一条不漏。"""
    rows = con.execute("SELECT id, batch_id, doc_json FROM pending_questions").fetchall()
    hits: list[dict] = []
    for row in rows:
        document = json.loads(row["doc_json"])
        answer = document.get("answer")
        text = ""
        if isinstance(answer, dict):
            text = str(answer.get("content") or answer.get("final") or "")
        elif answer is not None:
            text = str(answer)
        markers = [marker for marker in answer_extract.ANSWER_MARKERS if marker in text]
        if markers:
            hits.append({
                "id": row["id"],
                "batch_id": row["batch_id"],
                "type": document.get("type"),
                "markers": markers,
                "answer": text[:120],
            })
    return hits


def plan(con: sqlite3.Connection) -> list[dict]:
    rows = con.execute("SELECT id, batch_id, doc_json FROM pending_questions").fetchall()
    entries: list[dict] = []
    for row in rows:
        document = json.loads(row["doc_json"])
        before = document.get("answer")
        before_text = str(before.get("content") or before.get("final") or "") \
            if isinstance(before, dict) else ""
        before_solution = str(document.get("solution") or "")
        moved = answer_extract.split_answer_markers(document)
        if moved is None:
            continue
        after_text = str((document.get("answer") or {}).get("content") or "") \
            if isinstance(document.get("answer"), dict) else ""
        entries.append({
            "id": row["id"],
            "batch_id": row["batch_id"],
            "type": document.get("type"),
            "before_answer": before_text,
            "after_answer": after_text,
            "moved_chars": moved["moved_chars"],
            "before_answer_chars": len(before_text),
            "before_solution_chars": len(before_solution),
            "after_solution_chars": int(moved["solution_chars"]),
            "after_solution_head": str(document.get("solution") or "")[:80],
            "gate": answer_extract.save_gate_problems(document),
            "document": document,
        })
    return entries


def main() -> int:
    parser = argparse.ArgumentParser(description="answer 里的解析标记搬进 solution")
    parser.add_argument("--apply", action="store_true", help="真的写库（默认只预演）")
    parser.add_argument("--db", default=str(DEFAULT_DB), help="pending.db 路径")
    args = parser.parse_args()

    db_path = Path(args.db)
    if not db_path.exists():
        print("找不到库文件：" + str(db_path))
        return 2

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")

    con = sqlite3.connect(str(db_path))
    con.row_factory = sqlite3.Row
    try:
        before_hits = scan(con)
        entries = plan(con)
        applied = 0
        if args.apply and entries:
            backup = REPORT_DIR / ("pending.db.before-" + stamp)
            shutil.copy2(db_path, backup)
            print("已备份：" + str(backup))
            try:
                for entry in entries:
                    con.execute(
                        "UPDATE pending_questions SET doc_json = ? WHERE id = ?",
                        (_dumps(entry["document"]), entry["id"]),
                    )
                con.commit()
                applied = len(entries)
            except BaseException:
                con.rollback()
                raise
        after_hits = scan(con) if args.apply else before_hits
    finally:
        con.close()

    table = [
        {
            "序号": index,
            "id": entry["id"],
            "批次": entry["batch_id"],
            "题型": entry["type"],
            "原 answer": entry["before_answer"],
            "新 answer": entry["after_answer"],
            "移走字数": entry["moved_chars"],
            "解析字数": entry["before_solution_chars"],
            "搬后解析字数": entry["after_solution_chars"],
            "校验": "通过" if not entry["gate"] else "；".join(entry["gate"]),
        }
        for index, entry in enumerate(entries, start=1)
    ]
    payload = {
        "stamp": stamp,
        "db": str(db_path),
        "applied": applied,
        "planned": len(entries),
        "before_hits": len(before_hits),
        "after_hits": len(after_hits),
        "rows": table,
        "residual": after_hits,
    }
    report = REPORT_DIR / ("report-" + stamp + (".json" if args.apply else "-dryrun.json"))
    with io.open(report, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=1)

    print("库：" + str(db_path))
    print("待搬：" + str(len(entries)) + " 条；已写库：" + str(applied) + " 条")
    print("搬前残留：" + str(len(before_hits)) + " 条；搬后残留：" + str(len(after_hits)) + " 条")
    print("报告：" + str(report))
    for row in table:
        print("  #" + str(row["序号"]) + " " + row["id"] + " [" + str(row["批次"]) + "] "
              + repr(row["原 answer"]) + " -> " + repr(row["新 answer"])
              + " 移走 " + str(row["移走字数"]) + " 字，校验 " + row["校验"])
    return 0 if not after_hits else 1


if __name__ == "__main__":
    raise SystemExit(main())
