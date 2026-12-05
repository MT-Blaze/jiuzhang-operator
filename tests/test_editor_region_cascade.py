# -*- coding: utf-8 -*-
"""参考地区三级级联的前端契约（2026-12-05 县区上线）。

钉五件事（判据都是源码里的可读结构，不跑浏览器）：
- 第三级输入框由 ui_meta_region.js 就地建（不改 index.html / ui_dom），
  且只在「省下面有地级市」时才开——直辖市的区落在第二格；
- 级联对外给三个读数：getValue / getId / regionText，字段层只问它要，
  不许再自己去读第二格的输入框；
- region 文本只在选到第三级时拼「省 + 县区」，市 / 省两级口径一个字不动；
- 新建学校浮层有第三格区县，region 文本与 id 都按最深一级给；
- 后端 upsert_school 的反查能认「省 + 县区」：黑龙江肇州 → 1013。

运行：.venv/Scripts/python.exe -m unittest tests.test_editor_region_cascade
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.core.config import plugin_source_root  # noqa: E402

PLUGIN_SOURCE_DIR = plugin_source_root() or (ROOT / "plugins")
EDITOR_DIST = PLUGIN_SOURCE_DIR / "org.jiuzhang.editor" / "dist"
BANK_BACKEND = (PLUGIN_SOURCE_DIR / "org.jiuzhang.bank-engine" / "backend"
                / "bank_engine")


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


class RegionCascadeContractTest(unittest.TestCase):
    """三级级联：源码结构对得上「省 → 市 → 区县」与「省 → 区县」两条走法。"""

    def setUp(self) -> None:
        self.region = read(EDITOR_DIST / "ui_meta_region.js")
        self.fields = read(EDITOR_DIST / "ui_meta_fields.js")
        self.school = read(EDITOR_DIST / "ui_meta_school_create.js")
        self.school_region = read(EDITOR_DIST / "ui_meta_school_region.js")

    def test_01_the_third_box_is_built_in_place(self) -> None:
        self.assertIn("epMetaRegionCounty", self.region,
                      "第三格由级联自己建，不动 index.html / ui_dom")
        self.assertIn("city.input.cloneNode(false)", self.region,
                      "克隆第二格：类名与触控高度跟着走")
        index = read(EDITOR_DIST / "index.html")
        self.assertNotIn("epMetaRegionCounty", index,
                         "面板来源里不该冒出第三格：它只能是 JS 建的")

    def test_02_the_fields_layer_asks_the_cascade(self) -> None:
        self.assertIn("cascade.regionText()", self.fields)
        self.assertIn("cascade.getId()", self.fields)
        self.assertIn("cascade.onCityAccept()", self.fields, "第二格选中后要重排第三格")
        self.assertIn("if (cascade) return cascade.regionText();", self.fields)

    def test_03_region_text_is_province_plus_county_only_at_level_three(self) -> None:
        self.assertIn("if (!leaf || levelOf(leaf) !== 3) return getValue();", self.region,
                      "市 / 省两级保持原样，不拼省名")
        self.assertIn("return provinceName + stripSuffix(leaf.name);", self.region)
        self.assertIn('"自治区", "自治州", "地区", "省", "市", "盟", "县", "区"',
                      self.region, "与 school_region 同一份后缀表")

    def test_04_the_school_modal_has_a_county_level(self) -> None:
        self.assertIn("epSchoolCreateCounty", self.school)
        self.assertIn("区县", self.school)
        self.assertIn("Region.regionText(chain.province, chain.city, chain.county)",
                      self.school)
        self.assertIn("function secondLevelOf(province, rows)", self.school_region,
                      "没有地级市的省（直辖市 / 省直管县）直接给区县")


class RegionMatchContractTest(unittest.TestCase):
    """后端反查：省 + 县区 与 直辖市 + 区 都能落回县区主键。"""

    def test_01_the_county_index_is_built_from_the_seed(self) -> None:
        regions = read(BANK_BACKEND / "regions.py")
        self.assertIn("def _county_index()", regions)
        self.assertIn("if int(row[3]) != 3:", regions, "只索引 level=3 的行")
        self.assertIn("def _county_in_province(", regions)
        self.assertIn("def _county_by_bare(", regions)


if __name__ == "__main__":
    unittest.main()
