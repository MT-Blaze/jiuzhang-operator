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


class RegionCascadeUxContractTest(unittest.TestCase):
    """2026-12-06 交互契约：点开即全列、空格 / 失焦落第一个、三格短句占位。"""

    def setUp(self) -> None:
        self.region = read(EDITOR_DIST / "ui_meta_region.js")
        self.fields = read(EDITOR_DIST / "ui_meta_fields.js")
        self.combo = read(EDITOR_DIST / "ui_meta_combo.js")

    def test_01_the_three_placeholders_are_short_sentences(self) -> None:
        self.assertIn('province: "选择省份"', self.region)
        self.assertIn('city: "选择市/州"', self.region)
        self.assertIn('county: "选择区县"', self.region)
        self.assertIn('dom.panelMetaRegionEl.placeholder = "选择省份";', self.fields,
                      "省格的占位由字段层给：index.html 不在这次改动面里")
        for half in ("这个省下面没有可选区划", "这一级没有区县",
                     "区 / 县（可不选）", "市（可不选）", "先选市 / 县，再选区县"):
            self.assertNotIn(half, self.region, f"半截话 / 旧占位不许再出现：{half}")
        self.assertIn('countyUnderCity: "该市下无区县"', self.region,
                      "真没有下级时才用「该市下无区县」这种完整短句")

    def test_02_clicking_each_level_opens_its_whole_list(self) -> None:
        self.assertIn("openOnClick: true", self.fields)
        self.assertIn("maxAll: 200", self.fields)
        self.assertIn('dedupeBy: "id"', self.fields, "地区候选按主键去重：重名区县是两行")
        self.assertIn("openOnClick: true", self.region, "第三格（就地建）也点开即全列")
        self.assertIn("maxAll: 200", self.region)

    def test_03_space_picks_the_highlighted_item_and_blur_picks_the_first(self) -> None:
        self.assertIn("pickFirstOnSpace: true", self.fields)
        self.assertIn("autoPickFirstOnBlur: true", self.fields)
        self.assertIn("if (!pickFirstOnSpace || !open) return;", self.combo,
                      "空格只在列表打开时才算确认")
        self.assertIn(
            "var chosen = active >= 0 && matches[active] ? matches[active] : firstPickOf(matches);",
            self.combo, "空格必须先选当前高亮项，没高亮才退化为第一项")
        self.assertIn("if (chosen) pick(chosen);", self.combo)
        self.assertIn("pick(first, { focus: false });", self.combo,
                      "失焦自动选中不许把焦点抢回来")
        self.assertIn("if (!(pickOptions && pickOptions.focus === false)) input.focus();",
                      self.combo)

    def test_07_the_region_ranks_by_tier_then_pick_count(self) -> None:
        """与学校同一套两档：精确 / 前缀（≥2 字）压过模糊命中，档内看使用频次。"""
        self.assertIn("var rankByPick = Boolean(options.rankByPick);", self.combo)
        self.assertIn("if (rankByPick && global.JzoEditorMetaRank) {", self.combo,
                      "排序实现住在 ui_meta_rank.js，combo 只在开了 rankByPick 时调用")
        rank = read(EDITOR_DIST / "ui_meta_rank.js")
        self.assertIn("function createRank(deps)", rank)
        self.assertIn("function tierOf(item, needle)", rank)
        self.assertIn("needle.length >= 2 && name.indexOf(needle) === 0", rank)
        self.assertIn("function compare(a, b, needle, countOf)", rank)
        self.assertIn("var picks = pickOf(b.item, countOf) - pickOf(a.item, countOf);", rank)
        self.assertIn("createRank: createRank,", rank)
        self.assertIn("createRegionPicks: createRegionPicks,", rank)
        # 新模块必须先于字段层加载，否则 create() 时拿不到排序 / 频次实现。
        html = read(EDITOR_DIST / "index.html")
        self.assertIn('<script src="ui_meta_rank.js"></script>', html)
        self.assertLess(html.index('src="ui_meta_rank.js"'),
                        html.index('src="ui_meta_fields.js"'))
        self.assertLess(html.index('src="ui_meta_combo.js"'),
                        html.index('src="ui_meta_rank.js"'))
        # 地区三格必须显式开这一套；别的候选框不传 rankByPick 就一行不动。
        self.assertEqual(self.fields.count("rankByPick: true"), 2,
                         "省 / 市两格开频次排序")
        self.assertIn("rankByPick: true", self.region, "第三格（就地建）也开")
        self.assertIn("pickCount: regionPickOf", self.fields)
        self.assertIn("onPick: noteRegionPick", self.fields)
        self.assertIn("picks: regionPickOf", self.fields)
        self.assertIn("onPicked: noteRegionPick", self.fields)
        self.assertIn("JzoEditorMetaRank.createRegionPicks", self.fields)
        self.assertIn('hostCall("meta.region_picks", {})', rank,
                      "频次从宿主通道读稀疏表")
        self.assertIn('hostCall("meta.region_pick", { region_id: ident })', rank,
                      "选中即记一次，fire-and-forget")
        relay = read(ROOT / "static" / "js" / "stage_relay_io.js")
        command = read(ROOT / "static" / "js" / "stage_command.js")
        self.assertIn('"meta.region_picks", "meta.region_pick"', command,
                      "两个通道都要在 RELAY_METHODS 白名单里")
        self.assertIn('fetchJson("/api/meta/regions/picks")', relay)
        self.assertIn('withWriteToken("/api/meta/regions/pick"', relay)

    def test_04_the_long_list_is_capped_with_a_hint_row(self) -> None:
        self.assertIn("var cap = needle ? MAX_MATCHES : maxAll;", self.combo,
                      "全列表按字段上限截断，过滤态仍守 12 条")
        self.assertIn("function moreNote(total, shown)", self.combo)
        self.assertIn('" 条，继续输入缩小范围"', self.combo)
        self.assertIn('tail.className = "ep-pick-more";', self.combo)
        self.assertIn("if (moreText) {", self.combo)

    def test_05_scrolling_the_menu_itself_does_not_close_it(self) -> None:
        self.assertIn("if (target && (target === menu || (menu.contains && menu.contains(target)))) return;",
                      self.combo, "200 条的列表滚一下就关，等于长列表不可用")

    def test_06_children_are_filtered_by_parent(self) -> None:
        self.assertIn("childrenOf(provinceRow, 2)", self.region, "市按省的 parent_id 过滤")
        self.assertIn("childrenOf(cityRow, 3)", self.region, "县区按市的 parent_id 过滤")
        self.assertIn("if (!provinceRow) return { rows: allOfLevel(2), level: 2 };", self.region,
                      "还没选省时市格也要能给全部 334 条")
        self.assertIn("return { rows: counties, level: counties.length ? 3 : 0 };", self.region,
                      "直辖市第二格直接是区县")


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
