# -*- coding: utf-8 -*-
"""拼音检索：算法（initials / 全拼）、字典载荷与前端匹配三层钉桩。

钉六件事（2026-12-05 用户最终确认的口径）：
- 一个词只出**一个** initials 串与**一个**全拼串，不做变体数组；
- 多音字走 pypinyin 的词组模式：重庆 → cq / chongqing（不是 zq / zhongqing）；
- 词级覆盖表只兜 pypinyin 词组词典没收录的小地名（单县 → sx / shanxian）；
- 引擎字典载荷每项带 initials 与 pinyin（学校再加简称的 short_initials / short_pinyin），
  跟着 60 秒缓存一起算好，前端一个音节都不许现算；
- 录题端的 /api/bank/engine/meta 同一条口径（层级 / 类型 / 地区下拉读的就是它）；
- 前端只做匹配：中文子串照旧命中，纯字母时再比 initials / pinyin / short_initials / short_pinyin。

运行：.venv/Scripts/python.exe -m unittest tests.test_pinyin_initials
"""

from __future__ import annotations

import importlib.util
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.core.config import plugin_source_root, settings  # noqa: E402
from tests import bank_v2_support  # noqa: E402

PLUGIN_SOURCE_DIR = plugin_source_root() or (ROOT / "plugins")
EDITOR_DIST = PLUGIN_SOURCE_DIR / "org.jiuzhang.editor" / "dist"

# 验收表：这 21 个词的首字母必须逐字对上（用户点名的 20 个 + 「市级统考」的完整串）。
EXPECTED = {
    "学校统考": "xxtk",
    "市级统考": "sjt",
    "市级联考": "sjlk",
    "省内统考": "sntk",
    "全国统考": "qgtk",
    "区县统考": "qxtk",
    "模拟考": "mnk",
    "期中": "qz",
    "期末": "qm",
    "月考": "yk",
    "周测": "zc",
    "开学考": "kxk",
    "高考": "gk",
    "学业水平": "xysp",
    "竞赛": "js",
    "强基计划": "qjjh",
    "自主招生": "zzzs",
    "黑龙江": "hlj",
    "大庆": "dq",
    "哈三中": "hsz",
    "大庆实验中学": "dqsyzx",
}
# 「市级统考」的完整串：验收值 sjt 只是它的前缀，前缀命中就够了。
FULL = {"市级统考": "sjtk"}

# 点名要钉的「首字母 + 全拼」配对。
PAIRS = {
    "学校统考": ("xxtk", "xuexiaotongkao"),
    "哈三中": ("hsz", "hasanzhong"),
    "哈尔滨市第三中学校": ("hebsdszxx", "haerbinshidisanzhongxuexiao"),
    "大庆实验中学": ("dqsyzx", "daqingshiyanzhongxue"),
    "重庆": ("cq", "chongqing"),
    "长沙": ("cs", "changsha"),
    "厦门": ("xm", "xiamen"),
    "黑龙江": ("hlj", "heilongjiang"),
    "期中": ("qz", "qizhong"),
    "模拟考": ("mnk", "monikao"),
    "重要": ("zy", "zhongyao"),
}
# 词级覆盖表兜住的那几个小地名（pypinyin 词组词典没收录）。
WORD_FIXES = {
    "单县": ("sx", "shanxian"),
    "解州": ("xz", "xiezhou"),
}


def load_pinyin() -> ModuleType:
    """按源码路径装载 bank_engine.pinyin：它只 import pypinyin，可以单独装。"""
    path = (PLUGIN_SOURCE_DIR / "org.jiuzhang.bank-engine" / "backend"
            / "bank_engine" / "pinyin.py")
    spec = importlib.util.spec_from_file_location("jzo_probe_pinyin", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"无法装载 {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class PinyinInitialsTest(unittest.TestCase):
    """纯算法层：pypinyin 词组模式 + 词级覆盖表。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.pinyin = load_pinyin()

    def test_01_the_acceptance_table(self) -> None:
        for word, want in EXPECTED.items():
            with self.subTest(word=word):
                got = self.pinyin.pinyin_initials(word)
                self.assertIsInstance(got, str, word + " 的 initials 是单个字符串")
                self.assertTrue(got.startswith(want), "%s -> %s（要以前缀 %s 开头）"
                                % (word, got, want))

    def test_02_the_full_string_of_shiji_tongkao(self) -> None:
        """「sjt」能命中「市级统考」，靠的是它等于完整串的前缀。"""
        for word, want in FULL.items():
            got = self.pinyin.pinyin_initials(word)
            self.assertEqual(got, want, word)
            self.assertTrue(got.startswith(EXPECTED[word]), "验收值必须是完整串的前缀")

    def test_03_initials_and_full_pinyin_come_in_pairs(self) -> None:
        for word, want in PAIRS.items():
            with self.subTest(word=word):
                self.assertEqual(self.pinyin.pinyin_pair(word), want, word)

    def test_04_polyphones_go_through_the_phrase_dictionary(self) -> None:
        """「重庆」是 chóng qìng：词组模式才认得，逐字读会得到 zhongqing。"""
        self.assertEqual(self.pinyin.pinyin_initials("重庆"), "cq")
        self.assertEqual(self.pinyin.pinyin_full("重庆"), "chongqing")
        self.assertEqual(self.pinyin.pinyin_full("重要"), "zhongyao",
                         "同一颗「重」在别的词里仍读 zhong：覆盖表没有误伤普通词")
        self.assertEqual(self.pinyin.pinyin_initials("长沙市"), "css")
        self.assertEqual(self.pinyin.pinyin_full("重庆市"), "chongqingshi")

    def test_05_the_word_level_fix_table_only_covers_what_pypinyin_misses(self) -> None:
        from pypinyin import Style, lazy_pinyin

        for word, want in WORD_FIXES.items():
            with self.subTest(word=word):
                self.assertEqual(self.pinyin.pinyin_pair(word), want, word)
                raw = "".join(lazy_pinyin(word, style=Style.FIRST_LETTER))
                self.assertNotEqual(raw, want[0], "这一条正是 pypinyin 读不准才登记的")
        # 表里那段字换了词就失效：「单田芳」不是单县，按 pypinyin 读 dan。
        self.assertTrue(self.pinyin.pinyin_initials("单田芳").startswith("d"),
                        "覆盖表按整段匹配，绝不把「单」字一律读成 shan")

    def test_06_non_chinese_and_empty(self) -> None:
        self.assertEqual(self.pinyin.pinyin_initials("2022-2023学年"), "2022-2023xn")
        self.assertEqual(self.pinyin.pinyin_full("2022-2023学年"), "2022-2023xuenian")
        self.assertEqual(self.pinyin.pinyin_initials("L2"), "l2", "英文字母统一小写")
        self.assertEqual(self.pinyin.pinyin_initials(""), "")
        self.assertEqual(self.pinyin.pinyin_full(None), "")


class DictionaryPayloadTest(unittest.TestCase):
    """载荷层：真引擎字典的每一行都带 initials / pinyin（学校再多简称两份）。"""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self._saved = (settings.workspace_id, os.environ.get("JZO_DATA_DIR"),
                       os.environ.get("JZO_PLUGINS_DIR"))
        os.environ["JZO_DATA_DIR"] = self.tmp.name
        os.environ["JZO_PLUGINS_DIR"] = str(bank_v2_support.plugin_source_dir())
        settings.workspace_id = None
        self.addCleanup(self._restore)
        self.service = bank_v2_support.install()
        self.addCleanup(bank_v2_support.uninstall)
        self.dicts = self.service.dictionaries()

    def _restore(self) -> None:
        workspace_id, data_dir, plugins = self._saved
        settings.workspace_id = workspace_id
        for key, value in (("JZO_DATA_DIR", data_dir), ("JZO_PLUGINS_DIR", plugins)):
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    def test_01_every_row_carries_initials_and_pinyin(self) -> None:
        for key in ("exam_types", "exam_levels", "regions", "schools"):
            self.assertTrue(self.dicts[key], key + " 要有真实字典行")
            for row in self.dicts[key]:
                with self.subTest(key=key, name=row.get("name")):
                    for field in ("initials", "pinyin"):
                        value = row.get(field)
                        self.assertIsInstance(value, str,
                                              key + " 的 " + field + " 是单个字符串，不是数组")
                        self.assertTrue(value, key + " 的 " + field + " 不许是空的")
                        self.assertNotRegex(value, r"[\s]+", "拼音串里不留空白")

    def test_02_schools_carry_the_short_name_spellings_too(self) -> None:
        schools = self.dicts["schools"]
        for row in schools:
            for field in ("short_initials", "short_pinyin"):
                self.assertIn(field, row, "学校要带简称的拼音（老师搜的是简称）")
                self.assertIsInstance(row[field], str)
        by_short = {str(row["short_name"]): row for row in schools}
        hit = by_short["哈三中"]
        self.assertEqual(hit["initials"], "hebsdszxx")
        self.assertEqual(hit["pinyin"], "haerbinshidisanzhongxuexiao")
        self.assertEqual(hit["short_initials"], "hsz")
        self.assertEqual(hit["short_pinyin"], "hasanzhong")
        self.assertEqual(int(hit["id"]), 258, "种子里的哈三中是 258 号")
        self.assertEqual(by_short["大庆实验"]["initials"], "dqsyzx",
                         "大庆实验中学的全称首字母：dqsyzx")
        self.assertEqual(by_short["大庆实验"]["pinyin"], "daqingshiyanzhongxue")

    def test_03_levels_types_and_regions_match_the_acceptance_words(self) -> None:
        levels = {str(row["name"]): row for row in self.dicts["exam_levels"]}
        self.assertEqual(levels["学校统考"]["initials"], "xxtk")
        self.assertEqual(levels["学校统考"]["pinyin"], "xuexiaotongkao")
        self.assertEqual(levels["市级统考"]["initials"], "sjtk")
        types = {str(row["name"]): row for row in self.dicts["exam_types"]}
        self.assertEqual(types["模拟考"]["initials"], "mnk")
        self.assertEqual(types["期中"]["initials"], "qz")
        self.assertEqual(types["期末"]["initials"], "qm")
        regions = {str(row["name"]): row for row in self.dicts["regions"]}
        self.assertEqual(regions["黑龙江"]["initials"], "hlj")
        self.assertEqual(regions["黑龙江"]["pinyin"], "heilongjiang")
        self.assertEqual(regions["大庆"]["initials"], "dq")
        self.assertEqual(regions["重庆"]["initials"], "cq", "地区字典同样吃词组读音")

    def test_04_the_engine_meta_route_is_the_same_payload(self) -> None:
        """录题端下拉读的是 /api/bank/engine/meta：这条口子也得带两个拼音字段。"""
        routes = sys.modules[type(self.service).__module__ + ".routes"]
        meta = routes.engine_meta()
        for key in ("exam_types", "exam_levels", "regions"):
            self.assertTrue(meta[key], key + " 路由要回真字典")
            for row in meta[key]:
                with self.subTest(key=key, name=row.get("name")):
                    for field in ("initials", "pinyin"):
                        self.assertIsInstance(row.get(field), str)
                        self.assertTrue(row.get(field))
        levels = {str(row["name"]): row for row in meta["exam_levels"]}
        self.assertEqual(levels["学校统考"]["initials"], "xxtk")
        self.assertEqual({str(row["name"]): row["initials"]
                          for row in meta["regions"]}["黑龙江"], "hlj")


class DictionaryCacheTest(unittest.TestCase):
    """载荷缓存：拼音只算一次，命中 <5ms；学校写完立刻失效。

    没有这一层，每次 dictionaries() 都要为 347 所学校 + 370 个地区重算拼音
    （实测 190ms），录题端预填的 100ms 软预算当场被打穿，整批预填降级。
    """

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self._saved = (settings.workspace_id, os.environ.get("JZO_DATA_DIR"),
                       os.environ.get("JZO_PLUGINS_DIR"))
        os.environ["JZO_DATA_DIR"] = self.tmp.name
        os.environ["JZO_PLUGINS_DIR"] = str(bank_v2_support.plugin_source_dir())
        settings.workspace_id = None
        self.addCleanup(self._restore)
        self.service = bank_v2_support.install()
        self.addCleanup(bank_v2_support.uninstall)
        self.globals = type(self.service).dictionaries.__globals__

    def _restore(self) -> None:
        workspace_id, data_dir, plugins = self._saved
        settings.workspace_id = workspace_id
        for key, value in (("JZO_DATA_DIR", data_dir), ("JZO_PLUGINS_DIR", plugins)):
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    def test_01_the_first_build_happens_once_and_hits_are_under_five_ms(self) -> None:
        cache = self.globals["dict_cache"]
        cache.invalidate()
        times = []
        for _ in range(10):
            started = time.perf_counter()
            payload = self.service.dictionaries()
            times.append((time.perf_counter() - started) * 1000.0)
            self.assertTrue(payload["schools"], "缓存里必须有真字典")
            self.assertTrue(payload["schools"][0]["initials"], "缓存里必须带着拼音")
        cold, hits = times[0], times[1:]
        self.assertGreaterEqual(cold, max(hits), "首算不该比命中还快（那就说明没缓存住）")
        for index, spent in enumerate(hits, start=2):
            self.assertLess(spent, 5.0,
                            "第 %d 次必须 <5ms，实测 %.2fms" % (index, spent))
        # 同一份缓存反复发出去：内容必须一致，且不是同一个列表对象（防调用方改坏缓存）。
        first = self.service.dictionaries()["schools"]
        second = self.service.dictionaries()["schools"]
        self.assertEqual(len(first), len(second))
        self.assertIsNot(first, second, "每次回一份新的列表壳，缓存本体不许被外面改掉")

    def test_02_school_write_invalidates_the_cache(self) -> None:
        before = len(self.service.dictionaries()["schools"])
        self.service.upsert_school(
            {"id": "sch_c0ffee00001", "full_name": "拼音探针中学", "short_name": "拼中"}, "")
        after = self.service.dictionaries()["schools"]
        self.assertEqual(len(after), before + 1, "写完学校必须立刻出现在字典里")
        hit = [row for row in after if str(row["short_name"]) == "拼中"]
        self.assertEqual(len(hit), 1)
        self.assertEqual(hit[0]["initials"], "pytzzx", "全称首字母：拼音探针中学")
        self.assertEqual(hit[0]["pinyin"], "pinyintanzhenzhongxue")
        self.assertEqual(hit[0]["short_initials"], "pz", "简称首字母：拼中")
        self.assertEqual(hit[0]["short_pinyin"], "pinzhong")

    def test_03_the_ttl_is_sixty_seconds(self) -> None:
        self.assertEqual(self.globals["dict_cache"].DICT_TTL_SECONDS, 60.0,
                         "字典载荷缓存 60 秒：与录题端 autofill_store 的 60 秒同一口径")


class FrontendContractTest(unittest.TestCase):
    """前端只做匹配：候选项从字典行拿拼音，纯字母时比前缀 / 子串。"""

    def read(self, name: str) -> str:
        return (EDITOR_DIST / name).read_text(encoding="utf-8")

    def test_01_the_combo_matches_all_four_spellings(self) -> None:
        combo = self.read("ui_meta_combo.js")
        self.assertIn("var LETTERS = /^[a-z]+$/;", combo, "纯字母查询才比拼音")
        self.assertIn(
            'var SPELL_KEYS = ["initials", "pinyin", "short_initials", "short_pinyin"];',
            combo, "四份拼音都要进匹配池")
        self.assertIn("function initialsScore(item, needle)", combo)
        self.assertIn("function initialsOf(item)", combo)
        self.assertIn("var letters = initialsScore(item, needle);", combo,
                      "scoreOf 要把拼音分并进候选排序")
        self.assertIn("global.JzoEditorMetaCombo.initialsOf = initialsOf;", combo,
                      "同一份读数要能被兄弟文件复用")

    def test_02_the_field_layer_carries_spellings_from_dictionary_rows(self) -> None:
        fields = self.read("ui_meta_fields.js")
        self.assertIn("if (spell && spell.initials) item.initials = spell.initials;", fields,
                      "考试类型的拼音只能来自字典行，前端不许写死拼音表")
        self.assertIn("if (spell && spell.pinyin) item.pinyin = spell.pinyin;", fields)
        region = self.read("ui_meta_region.js")
        self.assertIn('["initials", "pinyin"].forEach(function (key) {', region,
                      "省 / 市候选项要带字典行给的拼音")

    def test_03_the_school_search_asks_the_server_with_the_raw_letters(self) -> None:
        """学校检索在服务端过滤：插件把原始输入原样递上去（hsz / ha 由后端认）。"""
        school = self.read("ui_meta_school.js")
        self.assertIn('hostCall("meta.schools", { q: picker.query, limit: SEARCH_LIMIT })',
                      school, "学校候选由后端按拼音过滤，前端不许自己过滤")
        self.assertIn("var SEARCH_LIMIT = 8;", school)

    def test_04_the_editor_backend_ranks_by_all_four_spellings(self) -> None:
        catalog = (PLUGIN_SOURCE_DIR / "org.jiuzhang.editor" / "backend" / "pending"
                   / "meta" / "school_catalog.py").read_text(encoding="utf-8")
        self.assertIn('_LETTERS = re.compile(r"^[a-z]+$")', catalog)
        self.assertIn('for column, weight in (("short_initials", 160), ("short_pinyin", 140),',
                      catalog, "简称的两种写法压过全称的")
        self.assertIn('"short_pinyin": _letters(row.get("short_pinyin")),', catalog,
                      "引擎算好的拼音要原样带进检索池")


if __name__ == "__main__":
    unittest.main()
