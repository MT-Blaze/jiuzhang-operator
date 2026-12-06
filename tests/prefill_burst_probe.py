"""复现探针：字典慢于 100ms 软预算时的预填（修复前 vs 修复后）。

真实工作区实测 dict_ms=103.0，已经擦着 DICT_BUDGET_SECONDS=0.1 的边；本探针把
字典读取固定加 120ms（同量级、可控），在**同一份真引擎 + 隔离数据目录**上跑两轮：

- BEFORE：按修复前的 dict_snapshot 逻辑（每次调用各起 worker、超时就把结果丢掉）；
- AFTER ：用修复后的 single-flight 逻辑。

每轮都做「单份对照 + 5 份顺序导入 + 5 份并发导入」，逐批读 meta_json，
记录 degraded 与 region_id / school_ids / exam_level_id。

运行：.venv\\Scripts\\python.exe -X utf8 tests\\prefill_burst_probe.py
"""

from __future__ import annotations

import io
import json
import os
import sqlite3
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.core.config import settings  # noqa: E402
from tests import bank_v2_support  # noqa: E402
from tests import editor_v2_support  # noqa: F401,E402
from app.core.pending import service  # noqa: E402
from app.core.pending.meta import autofill_store  # noqa: E402
from app.core.pending import db as pending_db  # noqa: E402

NAMES = [
    "大庆铁人中学2024-2025学年高一下学期期中考试数学.pdf",
    "哈三中2024-2025学年高三上学期期末考试数学.pdf",
    "大庆实验中学2024-2025学年高三第一次模拟考试数学.pdf",
    "大庆市大庆中学2024年6月月考高二数学.pdf",
    "哈尔滨市第三中学2023-2024学年高三上学期期中考试数学.pdf",
]
OUT = Path(r"E:\jiuzhang\.system_generated\prefill_burst\probe.txt")
REAL_SNAPSHOT = autofill_store.dict_snapshot


def meta_of(batch_id: str) -> dict:
    con = sqlite3.connect(str(pending_db.pending_db_path()))
    try:
        row = con.execute("SELECT meta_json FROM batches WHERE batch_id = ?", (batch_id,)).fetchone()
    finally:
        con.close()
    return json.loads(row[0] or "{}")


def summary(batch_id: str, label: str) -> dict:
    meta = meta_of(batch_id)
    block = meta.get("autofill") or {}
    return {
        "label": label,
        "batch_id": batch_id,
        "degraded": block.get("degraded"),
        "dict_ms": block.get("dict_ms"),
        "region_id": meta.get("region_id"),
        "school_ids": meta.get("school_ids"),
        "exam_level_id": meta.get("exam_level_id"),
        "grade_id": meta.get("grade_id"),
        "applied": block.get("applied"),
    }


def reset_state() -> None:
    """把录题侧快照清干净（等价新进程冷启动；engine 侧仍按真实现：已预热）。"""
    with autofill_store._DICT_LOCK:
        autofill_store._DICT_GEN += 1
        autofill_store._DICT_DATA = None
        autofill_store._DICT_AT = 0.0
        autofill_store._DICT_MS = 0.0
        autofill_store._DICT_FAILED_AT = 0.0
        autofill_store._DICT_JOB = None
        autofill_store._DICT_DONE = None


def old_snapshot(*, force: bool = False, allow_stale: bool = False):
    """修复前的实现：每次调用各起 worker，超时后结果丢在局部盒子里。"""
    now = time.monotonic()
    if not force and autofill_store._DICT_DATA is not None \
            and now - autofill_store._DICT_AT < autofill_store.DICT_TTL_SECONDS:
        return autofill_store._DICT_DATA, autofill_store._DICT_MS
    with autofill_store._DICT_LOCK:
        box: dict = {}
        started = time.monotonic()

        def _work() -> None:
            found = autofill_store._fetch_dicts()
            if found is not None:
                box["data"] = found

        worker = threading.Thread(target=_work, daemon=True)
        worker.start()
        worker.join(autofill_store.DICT_BUDGET_SECONDS)
        spent = time.monotonic() - started
        if "data" in box:
            autofill_store._DICT_DATA = box["data"]
            autofill_store._DICT_AT = time.monotonic()
            autofill_store._DICT_MS = spent
            return autofill_store._DICT_DATA, spent
        return None, spent


def install_slow_dict(seconds: float) -> None:
    real = autofill_store._fetch_dicts

    def slow() -> object:
        time.sleep(seconds)
        return real()

    autofill_store._fetch_dicts = slow


def setup() -> tempfile.TemporaryDirectory:
    tmp = tempfile.TemporaryDirectory()
    os.environ["JZO_DATA_DIR"] = tmp.name
    os.environ["JZO_PLUGINS_DIR"] = str(bank_v2_support.plugin_source_dir())
    settings.workspace_id = None
    bank_v2_support.install()
    return tmp


def run_case(say, tag: str, names: list[str], *, parallel: bool) -> list[dict]:
    reset_state()
    results: list[dict] = []
    lock = threading.Lock()

    def one(name: str, label: str) -> None:
        out = service.create_batch(source_name=name)
        with lock:
            results.append(out)
        say(f"[{tag}] {label} {out['batch_id']} immediate "
            + json.dumps(summary(out["batch_id"], label), ensure_ascii=False))

    started = time.monotonic()
    if parallel:
        with ThreadPoolExecutor(max_workers=len(names)) as pool:
            list(pool.map(lambda item: one(item[1], item[0]), list(enumerate(names))))
    else:
        for index, name in enumerate(names):
            one(name, f"#{index + 1}")
    say(f"[{tag}] 导入总耗时={(time.monotonic()-started)*1000:.1f}ms")
    # 响应返回这一刻（前端马上要拉批次列表）：立刻再读一遍
    for row in results:
        say(f"[{tag}] {row['batch_id']} at-response "
            + json.dumps(summary(row["batch_id"], row["batch_id"]), ensure_ascii=False))
    time.sleep(3.0)
    for row in results:
        say(f"[{tag}] {row['batch_id']} after-3s "
            + json.dumps(summary(row["batch_id"], row["batch_id"]), ensure_ascii=False))
    return results


def main() -> int:
    out = io.StringIO()

    def say(text: str = "") -> None:
        print(text)
        out.write(text + "\n")

    setup()

    say("=" * 30 + " NATURAL-BEFORE（修复前逻辑、不注入延迟） " + "=" * 30)
    autofill_store.dict_snapshot = old_snapshot
    run_case(say, "natural-before/single", NAMES[:1], parallel=False)
    run_case(say, "natural-before/seq5", NAMES, parallel=False)

    say("=" * 30 + " NATURAL-AFTER（single-flight、不注入延迟） " + "=" * 30)
    autofill_store.dict_snapshot = REAL_SNAPSHOT
    run_case(say, "natural-after/single", NAMES[:1], parallel=False)
    run_case(say, "natural-after/seq5", NAMES, parallel=False)

    install_slow_dict(0.12)

    say("=" * 30 + " BEFORE（修复前逻辑 + 字典慢 120ms） " + "=" * 30)
    autofill_store.dict_snapshot = old_snapshot
    run_case(say, "before/single", NAMES[:1], parallel=False)
    run_case(say, "before/seq5", NAMES, parallel=False)
    run_case(say, "before/par5", NAMES, parallel=True)
    time.sleep(0.5)

    say("=" * 30 + " AFTER（single-flight + 字典慢 120ms） " + "=" * 30)
    autofill_store.dict_snapshot = REAL_SNAPSHOT
    run_case(say, "after/single", NAMES[:1], parallel=False)
    run_case(say, "after/seq5", NAMES, parallel=False)
    run_case(say, "after/par5", NAMES, parallel=True)

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(out.getvalue(), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
