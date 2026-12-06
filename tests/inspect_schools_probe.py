from __future__ import annotations

import io
import sqlite3
from pathlib import Path

DB = Path(r"E:\jiuzhang\jiuzhang-operator\data\banks\org.jiuzhang.bank-engine.v2.db")
OUT = Path(r"E:\jiuzhang\.system_generated\real_schools.txt")
con = sqlite3.connect(str(DB))
con.row_factory = sqlite3.Row
rows = con.execute(
    "SELECT id, code, name, short_name, region_id FROM dim_schools"
    " WHERE name LIKE ? OR short_name LIKE ?",
    ("%铁人%", "%铁人%"),
).fetchall()
lines = ["matches=%d" % len(rows)]
for row in rows:
    lines.append(" | ".join(str(row[key]) for key in row.keys()))
OUT.parent.mkdir(parents=True, exist_ok=True)
OUT.write_text("\n".join(lines), encoding="utf-8")
print("\n".join(lines))
