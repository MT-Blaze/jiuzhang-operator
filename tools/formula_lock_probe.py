"""真模型公式锁定协议合规探针（阶段 2；隔离临时工作区，不写真实 data/）。

用法：
  .venv/Scripts/python.exe tools/formula_lock_probe.py --batches B-225 B-231 \
      --out .system_generated/formula_lock_probe_stage2/result.json

- 复制 ``data/config.toml`` 与默认工作区 ``.env`` 到临时目录，设 ``JZO_DATA_DIR`` 指向它；
  密钥只在进程内从临时 .env 读入环境变量，**不打印、不写入结果文件**。
- 从只读 ``data/pending.db`` 取 ``whole_markdown`` 样本，调用真实
  ``whole_parse.parse_paper_text``（内部 ``_call_model`` + content_locks 锁定/恢复）。
- 结果记录每题锁数量、restored/overwritten/missing/duplicated、是否回退/中止与 token 用量。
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
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[1]
PLUGIN_SRC = ROOT.parent / "jiuzhang-plugins" / "src" / "org.jiuzhang.editor" / "backend"


def _load_env_keys(path: Path) -> int:
    """把临时 .env 的 JZO_AIPOOL_* 载入进程环境；只返回载入条数。"""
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


def _read_markdown(db_path: Path, batch_id: str) -> str:
    uri = db_path.resolve().as_uri() + "?mode=ro"
    con = sqlite3.connect(uri, uri=True)
    try:
        row = con.execute(
            "select route_json from batches where batch_id=?", (batch_id,)).fetchone()
    finally:
        con.close()
    if not row or not row[0]:
        return ""
    try:
        route = json.loads(row[0])
    except Exception:
        return ""
    return str(route.get("whole_markdown") or "")


def _prepare_isolated_data() -> tuple[tempfile.TemporaryDirectory, Path]:
    tmp = tempfile.TemporaryDirectory(prefix="jzo-lock-probe-")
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


def _load_backend() -> ModuleType:
    sys.path.insert(0, str(ROOT))
    sys.path.insert(0, str(PLUGIN_SRC))
    if "jzo_editor_backend" not in sys.modules:
        pkg = ModuleType("jzo_editor_backend")
        pkg.__path__ = [str(PLUGIN_SRC)]
        sys.modules["jzo_editor_backend"] = pkg
    from jzo_editor_backend.ingest.recognize import whole_parse
    return whole_parse


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batches", nargs="+", default=["B-225", "B-231"])
    parser.add_argument("--db", default=str(ROOT / "data" / "pending.db"))
    parser.add_argument("--out", default="")
    parser.add_argument("--limit-chars", type=int, default=0,
                        help=">0 时仅取 Markdown 前 N 字符（调试用）")
    args = parser.parse_args()

    tmp, isolated = _prepare_isolated_data()
    try:
        os.environ["JZO_DATA_DIR"] = str(isolated)
        env_loaded = _load_env_keys(isolated / "workspaces" / "default" / ".env")
        whole_parse = _load_backend()
        from jzo_editor_backend.ai.platform import center as ai_center
        binding = ai_center.resolve_task("solve")
        summary: dict = {
            "isolated": True,
            "env_keys_loaded": env_loaded,
            "binding": {
                "task": getattr(binding, "task", ""),
                "name": getattr(binding, "name", ""),
                "model": getattr(binding, "model", ""),
                "configured": bool(getattr(binding, "is_configured", False)),
            },
            "batches": {},
        }
        for batch_id in args.batches:
            markdown = _read_markdown(Path(args.db), batch_id)
            if args.limit_chars > 0:
                markdown = markdown[:args.limit_chars]
            item: dict = {"markdown_chars": len(markdown)}
            if not markdown.strip():
                item["error"] = "样本 Markdown 为空或批次不存在"
                summary["batches"][batch_id] = item
                continue
            result = asyncio.run(whole_parse.parse_paper_text(
                markdown, generate_answers=False))
            locks = result.get("math_locks") or {}
            created = int(locks.get("math_locks_created") or 0)
            restored = int(locks.get("math_locks_restored") or 0)
            warnings = [str(note) for note in result.get("warnings") or []]
            errors = [str(note) for note in result.get("errors") or []]
            item.update({
                "ok": bool(result.get("ok")),
                "questions": len(result.get("questions") or []),
                "math_locks": locks,
                "compliance_rate": round(restored / created, 4) if created else None,
                "ignored_protocol": any("公式锁定协议" in note for note in warnings),
                "partial_lock_abort": any("公式定位标记" in note for note in errors),
                "warnings": warnings[:20],
                "errors": errors[:10],
                "answer_coverage": result.get("answer_coverage") or {},
                "usage": result.get("usage") or {},
                "calls": result.get("calls", 0),
            })
            summary["batches"][batch_id] = item
            print("[%s] ok=%s questions=%s locks=%s compliance=%s ignored=%s abort=%s"
                  % (batch_id, item["ok"], item["questions"],
                     {k: locks.get(k, 0) for k in (
                         "math_locks_created", "math_locks_restored",
                         "math_locks_overwritten", "math_locks_missing",
                         "math_locks_duplicated")},
                     item["compliance_rate"], item["ignored_protocol"],
                     item["partial_lock_abort"]))
        out_text = json.dumps(summary, ensure_ascii=False, indent=2)
        if args.out:
            out_path = Path(args.out)
            if not out_path.is_absolute():
                out_path = ROOT / out_path
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(out_text + "\n", encoding="utf-8")
            print("结果已写入：%s" % out_path)
        return 0
    finally:
        tmp.cleanup()


if __name__ == "__main__":
    raise SystemExit(main())
