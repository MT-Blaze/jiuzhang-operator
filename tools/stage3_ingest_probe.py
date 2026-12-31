"""阶段 3 端到端真实验证探针（隔离临时工作区，不写真实 data/）。

覆盖：
- ``vision``：取历史批次页图，在临时工作区真实调用云端 AI OCR（每页 structured items）
  → 跨页合并 → 统一答案层 → 契约映射 → 临时待审池落池；
- ``mineru``：取历史批次 PDF，真实上传 MinerU 云端 → 整卷 Markdown → 真实文本模型
  整卷拆题（公式锁/零消费重试）→ 后处理/复核证据 → 契约映射 → 临时待审池落池。

用法：
  .venv/Scripts/python.exe tools/stage3_ingest_probe.py --mode vision --batch B-251 \
      --out .system_generated/stage3_vision_probe.json
  .venv/Scripts/python.exe tools/stage3_ingest_probe.py --mode mineru --batch B-252 \
      --out .system_generated/stage3_mineru_probe.json

密钥只从临时工作区 .env 读进进程环境，不打印、不写结果文件；所有待审池写入均发生在
临时目录，退出即销毁。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import time
import traceback
from datetime import datetime
from pathlib import Path
from types import ModuleType
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PLUGIN_SRC = ROOT.parent / "jiuzhang-plugins" / "src" / "org.jiuzhang.editor" / "backend"


def _load_env_keys(path: Path) -> int:
    loaded = 0
    if not path.is_file():
        return 0
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if key.startswith("JZO_AIPOOL_"):
            os.environ[key] = value.strip().strip('"').strip("'")
            loaded += 1
    return loaded


def _prepare_isolated_data() -> tuple[tempfile.TemporaryDirectory, Path]:
    tmp = tempfile.TemporaryDirectory(prefix="jzo-stage3-e2e-")
    target = Path(tmp.name)
    source_data = ROOT / "data"
    if (source_data / "config.toml").is_file():
        shutil.copy2(source_data / "config.toml", target / "config.toml")
    env_src = source_data / "workspaces" / "default" / ".env"
    env_dst = target / "workspaces" / "default" / ".env"
    env_dst.parent.mkdir(parents=True, exist_ok=True)
    if env_src.is_file():
        shutil.copy2(env_src, env_dst)
    return tmp, target


def _source_batch(db_path: Path, batch_id: str) -> dict[str, Any]:
    con = sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    try:
        row = con.execute("SELECT * FROM batches WHERE batch_id = ?", (batch_id,)).fetchone()
    finally:
        con.close()
    if row is None:
        raise RuntimeError("源批次不存在：%s" % batch_id)
    return dict(row)


def _copy_page_assets(pages: list[dict[str, Any]], source_data: Path, isolated: Path) -> int:
    source_dir = source_data / "pending_assets"
    target_dir = isolated / "pending_assets"
    target_dir.mkdir(parents=True, exist_ok=True)
    copied = 0
    for entry in pages:
        name = str(entry.get("name") or "")
        src = source_dir / name
        if name and src.is_file():
            shutil.copy2(src, target_dir / name)
            copied += 1
    return copied


def _create_temp_batch(isolated: Path, batch_id: str, name: str, pages: list[dict[str, Any]]) -> None:
    from jzo_editor_backend.pending import db as pending_db
    now = datetime.now().astimezone().isoformat(timespec="seconds")
    con = pending_db.connect()
    try:
        con.execute(
            "INSERT INTO batches (batch_id, label, created_at, updated_at, source_name,"
            " source_backup, source_sha256, page_assets_json, scan_batch, route_json)"
            " VALUES (?, ?, ?, ?, ?, '', '', ?, 1, '{}')",
            (batch_id, "probe", now, now, name,
             json.dumps(pages, ensure_ascii=False)))
        con.commit()
    finally:
        con.close()


def _load_backend() -> None:
    sys.path.insert(0, str(ROOT))
    sys.path.insert(0, str(PLUGIN_SRC))
    if "jzo_editor_backend" not in sys.modules:
        pkg = ModuleType("jzo_editor_backend")
        pkg.__path__ = [str(PLUGIN_SRC)]
        sys.modules["jzo_editor_backend"] = pkg


def _run_vision(batch_id: str, source_data: Path, isolated: Path) -> dict[str, Any]:
    row = _source_batch(source_data / "pending.db", batch_id)
    pages = json.loads(row.get("page_assets_json") or "[]")
    copied = _copy_page_assets(pages, source_data, isolated)
    temp_batch = "B-901"
    _create_temp_batch(isolated, temp_batch, str(row.get("source_name") or ""), pages)
    from jzo_editor_backend.ingest.recognize import vision_whole
    from jzo_editor_backend.pending import db as pending_db
    route: dict[str, Any] = {}
    started = time.monotonic()
    outcome = asyncio.run(vision_whole.run(
        temp_batch, str(row.get("source_name") or "probe.pdf"), b"", pages, route,
        on_progress=lambda _text: None))
    elapsed = round(time.monotonic() - started, 1)
    con = pending_db.connect()
    try:
        rows = con.execute(
            "SELECT doc_json FROM pending_questions WHERE batch_id = ?", (temp_batch,)).fetchall()
    finally:
        con.close()
    docs = []
    for qrow in rows:
        try:
            docs.append(json.loads(qrow[0]))
        except Exception:
            pass
    review = route.get("review_plan") if isinstance(route.get("review_plan"), dict) else {}
    answer_fidelity = route.get("answer_fidelity")
    return {
        "mode": "vision",
        "source_batch": batch_id,
        "source_name": row.get("source_name"),
        "pages": len(pages),
        "page_assets_copied": copied,
        "elapsed_seconds": elapsed,
        "ok": bool(outcome.get("ok")),
        "persisted": len(docs),
        "with_answer": sum(1 for d in docs if isinstance(d.get("answer"), dict)
                           and (d["answer"].get("final") or d["answer"].get("content"))),
        "with_solution": sum(1 for d in docs if str(d.get("solution") or "").strip()),
        "outcome": {k: outcome.get(k) for k in ("filled", "attempted", "detail", "pages")},
        "route_warnings": list(route.get("warnings") or [])[:10],
        "vision_verify": route.get("vision_verify"),
        "review_plan_summary": review.get("summary"),
        "transcript_alignment": {
            k: (route.get("transcript_alignment") or {}).get(k)
            for k in ("kind", "pages", "total", "aligned_to_page", "matched_segment")},
        "table_evidence": {
            k: (route.get("table_evidence") or {}).get(k)
            for k in ("kind", "count", "html", "tabular", "pipe")},
        "answer_fidelity": {
            k: (answer_fidelity or {}).get(k)
            for k in ("checked", "structure_count", "diff_count")},
    }


def _run_mineru(batch_id: str, source_data: Path, isolated: Path) -> dict[str, Any]:
    row = _source_batch(source_data / "pending.db", batch_id)
    pages = json.loads(row.get("page_assets_json") or "[]")
    copied = _copy_page_assets(pages, source_data, isolated)
    backup = json.loads(row.get("source_backup") or "[]")
    pdf_name = next((Path(item).name for item in backup if str(item).lower().endswith(".pdf")),
                    "probe.pdf")
    pdf_path = source_data / str(backup[0]) if backup else Path("")
    if not pdf_path.is_file():
        raise RuntimeError("源 PDF 不存在：%s" % pdf_path)
    data = pdf_path.read_bytes()
    from jzo_editor_backend.ai.platform import center as ai_center
    from jzo_editor_backend.ingest.recognize import (mineru_whole, whole_parse,
                                                     shared as recognize_shared)
    from jzo_editor_backend.pending import service as pending_service
    binding = ai_center.find_mineru() or ai_center.resolve_task("mineru")
    if not getattr(binding, "is_configured", False):
        return {"mode": "mineru", "source_batch": batch_id, "ok": False,
                "error": "MinerU 未配置 API Key/Base URL"}
    decision = mineru_whole.decide_pdf(pdf_name, data)
    if not decision.get("ok"):
        return {"mode": "mineru", "source_batch": batch_id, "ok": False,
                "error": decision.get("reason") or "PDF 无法整卷送 MinerU"}
    started = time.monotonic()
    outcome = asyncio.run(asyncio.to_thread(
        mineru_whole.send, binding, decision, lambda _event: None))
    mineru_elapsed = round(time.monotonic() - started, 1)
    if not outcome.get("ok"):
        return {"mode": "mineru", "source_batch": batch_id, "ok": False,
                "elapsed_seconds": mineru_elapsed,
                "error": str(outcome.get("detail") or "MinerU 返回失败")[:500]}
    markdown = str(outcome.get("markdown") or "")
    route: dict[str, Any] = {}
    parse_started = time.monotonic()
    result = asyncio.run(whole_parse.parse_paper_text(
        markdown,
        page_texts=outcome.get("page_texts") if isinstance(outcome.get("page_texts"), list) else None,
        layout=outcome.get("layout") if isinstance(outcome.get("layout"), list) else None,
        image_assets=outcome.get("images") if isinstance(outcome.get("images"), dict) else None,
        route=route, label=batch_id, paper_title=pdf_name, generate_answers=False))
    parse_elapsed = round(time.monotonic() - parse_started, 1)
    questions = result.get("questions") or []
    temp_batch = "B-902"
    _create_temp_batch(isolated, temp_batch, str(row.get("source_name") or ""), pages)
    saved = failed = 0
    for index, question in enumerate(questions, start=1):
        number, _paper = whole_parse._question_no(question)
        try:
            document, _option_refs, _stem_refs, entry = whole_parse.parsed_to_document(
                question, number or index)
            payload: dict[str, Any] = {"question": document, "page_no": 1}
            if entry is not None:
                from jzo_editor_backend.ingest.intake import text as intake_text
                warnings: list[str] = []
                intake_text.apply_entry(document, entry, warnings)
            pending_service.save_draft([payload], batch_id=temp_batch, origin="probe")
            saved += 1
        except Exception as exc:  # noqa: BLE001
            failed += 1
            route.setdefault("probe_save_errors", []).append("%s: %s" % (index, str(exc)[:160]))
    locks = result.get("math_locks") or {}
    coverage = result.get("answer_coverage") or {}
    review = result.get("review_plan") or {}
    return {
        "mode": "mineru",
        "source_batch": batch_id,
        "source_name": row.get("source_name"),
        "pdf_pages": decision.get("pages"),
        "page_assets_copied": copied,
        "elapsed_seconds": round(mineru_elapsed + parse_elapsed, 1),
        "mineru_elapsed_seconds": mineru_elapsed,
        "parse_elapsed_seconds": parse_elapsed,
        "mineru_ok": True,
        "ok": bool(result.get("ok")),
        "markdown_chars": len(markdown),
        "questions": len(questions),
        "persisted_temp": saved,
        "save_failed": failed,
        "math_locks": locks,
        "errors": list(result.get("errors") or [])[:5],
        "warnings": list(result.get("warnings") or [])[:10],
        "answer_coverage": {
            k: coverage.get(k) for k in (
                "expected", "accepted", "with_answer", "with_solution", "empty_answer")},
        "review_plan_summary": review.get("summary"),
        "transcript_alignment": {
            k: (result.get("transcript_alignment") or {}).get(k)
            for k in ("kind", "pages", "total", "aligned_to_page", "matched_segment")},
        "table_evidence": {
            k: (result.get("table_evidence") or {}).get(k)
            for k in ("kind", "count", "html", "tabular", "pipe")},
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("vision", "mineru", "all"), default="all")
    parser.add_argument("--batch", default="B-251")
    parser.add_argument("--mineru-batch", default="")
    parser.add_argument("--out", default="")
    args = parser.parse_args()
    tmp, isolated = _prepare_isolated_data()
    try:
        os.environ["JZO_DATA_DIR"] = str(isolated)
        env_loaded = _load_env_keys(isolated / "workspaces" / "default" / ".env")
        _load_backend()
        source_data = ROOT / "data"
        summary: dict[str, Any] = {
            "isolated": True, "env_keys_loaded": env_loaded, "batches": {}}
        if args.mode in ("vision", "all"):
            started = time.monotonic()
            try:
                summary["batches"]["vision"] = _run_vision(args.batch, source_data, isolated)
            except Exception as exc:  # noqa: BLE001 - 失败如实记录
                summary["batches"]["vision"] = {
                    "mode": "vision", "source_batch": args.batch, "ok": False,
                    "error": str(exc)[:500], "trace": traceback.format_exc()[-1200:]}
            summary["batches"]["vision"]["wall_seconds"] = round(time.monotonic() - started, 1)
        if args.mode in ("mineru", "all"):
            target = args.mineru_batch or args.batch
            started = time.monotonic()
            try:
                summary["batches"]["mineru"] = _run_mineru(target, source_data, isolated)
            except Exception as exc:  # noqa: BLE001
                summary["batches"]["mineru"] = {
                    "mode": "mineru", "source_batch": target, "ok": False,
                    "error": str(exc)[:500], "trace": traceback.format_exc()[-1200:]}
            summary["batches"]["mineru"]["wall_seconds"] = round(time.monotonic() - started, 1)
        text = json.dumps(summary, ensure_ascii=False, indent=2)
        if args.out:
            out_path = Path(args.out)
            if not out_path.is_absolute():
                out_path = ROOT / out_path
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(text + "\n", encoding="utf-8")
            print("结果已写入：%s" % out_path)
        print(json.dumps(summary, ensure_ascii=False)[:2000])
        return 0
    finally:
        tmp.cleanup()


if __name__ == "__main__":
    raise SystemExit(main())
