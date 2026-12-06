"""探针（临时）：看真实 347 行字典里「哈师大附中」这一条与首字母子序列的命中面。"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.core.config import settings  # noqa: E402
from tests import bank_v2_support  # noqa: E402
from tests import editor_v2_support  # noqa: F401,E402

from app.core.pending.meta import autofill, autofill_school, autofill_store, school_catalog  # noqa: E402


def _sub(needle: str, hay: str) -> bool:
    it = iter(hay)
    return all(ch in it for ch in needle)


class Probe(unittest.TestCase):
    def test_probe(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        os.environ["JZO_DATA_DIR"] = tmp.name
        os.environ["JZO_PLUGINS_DIR"] = str(bank_v2_support.plugin_source_dir())
        settings.workspace_id = None
        bank_v2_support.install()
        self.addCleanup(bank_v2_support.uninstall)
        found = autofill_store._fetch_dicts()
        self.assertIsNotNone(found)
        schools = found["schools"]
        print("\nSCHOOLS =", len(schools))
        sample = schools[0]
        print("KEYS =", sorted(sample.keys()))
        for row in schools:
            if int(row.get("id") or 0) == 180 or "哈尔滨师范大学" in str(row.get("name")):
                print("TARGET =", {k: row.get(k) for k in ("id", "code", "name", "short_name", "initials", "pinyin", "short_initials", "short_pinyin", "region_id")})
        regions = found["regions"]
        print("REGION 66/65 =", {r["id"]: r for r in regions if int(r.get("id") or 0) in (65, 66)})

        # 子序列命中面（initials / short_initials）
        for needle in ("hsdfz", "hsz", "dqsyzx", "zzzq", "abcd", "hsdfzs"):
            hits = []
            for row in schools:
                for col in ("initials", "short_initials"):
                    value = str(row.get(col) or "")
                    if value and needle in value:
                        hits.append((row.get("name"), col, "SUBSTR"))
                        break
                    if value and _sub(needle, value):
                        hits.append((row.get("name"), col, "SUBSEQ"))
                        break
            print("Q", needle, "->", hits[:8], "n=", len(hits))

        # 中文片段与中文子序列
        flat = autofill.flat_of("哈师大附中2022-2023学年高一10月月考试题+答案")
        print("FLAT =", flat)
        print("SCHOOL_OF =", autofill_school.school_of(flat))
        hit = autofill_school.school_hit(flat, schools)
        print("SCHOOL_HIT =", None if hit is None else (hit[0].get("name"), hit[1], hit[2]))
        frag = autofill_school.school_of(flat)
        sub_chinese = [row.get("name") for row in schools
                       if frag and _sub(frag, str(row.get("name") or ""))]
        print("CN SUBSEQ hits for", frag, "->", sub_chinese[:10], "n=", len(sub_chinese))
        print("CATALOG rows =", len(school_catalog.snapshot()["schools"]))


if __name__ == "__main__":
    unittest.main()
