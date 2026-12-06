r"""一次性数据修复：把被「跨批污染」的地区改回学校所在地。

2026-12-06 现场：B-002「大庆铁人2022-2023学年度高一上学期第一次月考试题+答案」建批时
region_id=71（大庆）是对的，21:11:16 被另一个客户端（整页启动后立即 PATCH）用上一批的
44（抚顺）覆盖；mark_manual 按「值变了」记成 source=manual，从此锁死。根因在前端
（切批时上一批排队的自动同步写到了新批，见 dist/ui_std_name.js 的 metaBatchId 守卫），
数据这半边由本脚本收尾。

```
.venv\Scripts\python.exe tests\meta_region_refresh.py                  # 只报告，不改库
.venv\Scripts\python.exe tests\meta_region_refresh.py --apply          # 真的写回
.venv\Scripts\python.exe tests\meta_region_refresh.py --apply --batch B-002
```

判据（只认三样，全部来自库里已有的东西）：这一批**认得出学校**（school_ids / school_id
→ dim_schools.region_id），meta 里的 region_id 与学校所在地不一致，且这一格地区是
source=manual（人工留痕）。修复只改 batches.meta_json 的 region_id / region /
autofill.fields.region 三处，不碰题目、不碰卷名；想留后路就先备份 data/pending.db。
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _bootstrap() -> None:
    """挂 editor 后端别名 + 装题库引擎：学校与区划要从 bank.provider 的字典快照取。"""
    from tests import bank_v2_support  # noqa: F401 - 安装即用
    from tests import editor_v2_support  # noqa: F401 - 旧路径别名

    bank_v2_support.install()


def _db_path() -> str:
    from app.core.pending import db as pending_db

    return str(pending_db.pending_db_path())


def read_meta(batch_id: str) -> dict:
    con = sqlite3.connect(_db_path())
    try:
        row = con.execute("SELECT meta_json FROM batches WHERE batch_id = ?",
                          (batch_id,)).fetchone()
    finally:
        con.close()
    if row is None:
        return {}
    try:
        value = json.loads(row[0] or "{}")
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def write_meta(batch_id: str, meta: dict) -> None:
    from jzo_plugin_sdk import wire

    con = sqlite3.connect(_db_path())
    try:
        con.execute("UPDATE batches SET meta_json = ? WHERE batch_id = ?",
                    (wire.dumps(meta, ensure_ascii=False, separators=(",", ":")), batch_id))
        con.commit()
    finally:
        con.close()


def batch_ids() -> list[str]:
    con = sqlite3.connect(_db_path())
    try:
        rows = con.execute("SELECT batch_id FROM batches ORDER BY batch_id").fetchall()
    finally:
        con.close()
    return [str(row[0]) for row in rows]


def history_regions(limit: int = 6) -> list[str]:
    """meta_history 里最近用过的地区：只作旁证（每次保存都会写一条，不是判据）。"""
    con = sqlite3.connect(_db_path())
    try:
        rows = con.execute(
            "SELECT value FROM meta_history WHERE kind = 'region'"
            " ORDER BY updated_at DESC, value ASC LIMIT ?", (int(limit),)).fetchall()
    finally:
        con.close()
    return [str(row[0]) for row in rows]


def _dicts() -> dict:
    from app.core.pending.meta import autofill_store

    found, _spent = autofill_store.dict_snapshot(allow_stale=True)
    return found if isinstance(found, dict) else {}


def school_area(meta: dict, dicts: dict) -> tuple[dict | None, dict | None, dict | None]:
    """这一批的学校 → (学校行, 市级区划行, 省级父级行)；认不出学校回三个 None。"""
    from app.core.pending.meta.autofill_school import school_region

    codes = [str(item) for item in (meta.get("school_ids") or []) if str(item)]
    primary = str(meta.get("school_id") or "")
    if primary and primary not in codes:
        codes.insert(0, primary)
    if not codes:
        return None, None, None
    row = next((item for item in dicts.get("schools") or []
                if isinstance(item, dict) and str(item.get("code") or "") == codes[0]), None)
    if row is None:
        return None, None, None
    city, province = school_region(row, dicts.get("regions"))
    return row, city, province


def _int_or_none(value) -> int | None:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def inspect(batch_id: str, meta: dict, dicts: dict) -> dict:
    """查一批：学校所在地 vs 库里那一格地区，判定是不是跨批污染。"""
    school, city, province = school_area(meta, dicts)
    fields = (meta.get("autofill") or {}).get("fields") or {}
    trace = fields.get("region") if isinstance(fields.get("region"), dict) else {}
    current = _int_or_none(meta.get("region_id"))
    source = str(trace.get("source") or "")
    old_name = str(meta.get("region") or "")
    target = None if city is None else _int_or_none(city.get("id"))
    return {
        "batch_id": batch_id,
        "school_name": str((school or {}).get("name") or ""),
        "school_code": str((school or {}).get("code") or ""),
        "school_region": target,
        "school_region_name": str((city or {}).get("name") or ""),
        "school_province": _int_or_none((province or {}).get("id")),
        "school_province_name": str((province or {}).get("name") or ""),
        "current_region": current,
        "current_region_name": old_name,
        "current_source": source,
        # 三样缺一不可：认得出学校、地区与学校所在地不一致、这一格是人工留痕。
        "polluted": bool(target is not None and current is not None
                         and current != target and source == "manual"),
    }


def repair_batch(batch_id: str, *, apply: bool = True) -> dict:
    """修一批：region_id / region / autofill.fields.region 三处按学校所在地改写。"""
    meta = read_meta(batch_id)
    dicts = _dicts()
    found = inspect(batch_id, meta, dicts)
    if not found["polluted"]:
        return {**found, "changed": False, "written": False}
    if not apply:
        return {**found, "changed": True, "written": False}
    _, city, province = school_area(meta, dicts)
    target = int(city["id"])
    meta["region_id"] = target
    # 文本按同一行区划写（region 与 region_id 一致）：读回链路也按主键反查，两边同源。
    meta["region"] = str(city.get("name") or "")
    block = dict(meta.get("autofill") or {})
    fields = dict(block.get("fields") or {})
    note = ("来自学校 " + found["school_name"] + " 的所在地：市级区划 "
            + str(city.get("name") or "") + "（" + str(target) + "）")
    if province is not None:
        note += ("；省级联动到父级 " + str(province.get("name") or "")
                 + "（" + str(int(province["id"])) + "）")
    old = (found["current_region_name"] or "") + "（" + str(found["current_region"]) + "）"
    note += "；修复：原值「" + old + "」是跨批污染，已改回学校所在地"
    fields["region"] = {"source": "school", "id": target, "id_source": "dictionary",
                        "conflict": "", "note": note}
    applied = [name for name in (block.get("applied") or []) if name != "region"]
    applied.append("region")
    block.update({"fields": fields, "applied": applied})
    meta["autofill"] = block
    write_meta(batch_id, meta)
    return {**found, "changed": True, "written": True,
            "after": {"region_id": target, "source": "school"}}


def main(argv: list[str] | None = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):
        pass
    parser = argparse.ArgumentParser(description="把跨批污染的地区改回学校所在地")
    parser.add_argument("--apply", action="store_true", help="真的写回（默认只报告）")
    parser.add_argument("--batch", action="append", default=[],
                        help="只查 / 只修这一批（可重复；默认全部）")
    args = parser.parse_args(argv)

    _bootstrap()
    targets = [str(item).strip() for item in args.batch if str(item).strip()] or batch_ids()
    print("模式：" + ("写回" if args.apply else "只报告") + "；批次 " + str(len(targets)) + " 个")
    print("历史带出的地区（旁证）：" + ("、".join(history_regions()) or "（空）"))
    dirty = 0
    for batch_id in targets:
        report = repair_batch(batch_id, apply=args.apply)
        print("%s  学校=%s(%s)  学校所在地=%s(%s)  库里=%s/%s  %s" % (
            report["batch_id"], report["school_name"] or "-", report["school_code"] or "-",
            report["school_region_name"] or "-", report["school_region"],
            report["current_region"], report["current_source"] or "-",
            ("已写回 region_id=" + str((report.get("after") or {}).get("region_id")))
            if report.get("written") else ("待修" if report["polluted"] else "不动")))
        if report["polluted"]:
            dirty += 1
    print("跨批污染：" + str(dirty) + " 批" + ("" if args.apply else "（只报告，未写库）"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
