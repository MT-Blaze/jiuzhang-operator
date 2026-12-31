"""editor 灌库可诊断性单测：MinerU 逐题失败聚合账 + 失败面静态契约。

运行：``.venv/Scripts/python.exe -m unittest tests.test_editor_ingest_diagnostics``
覆盖：MinerU 三类失败（接口/解析/回填）计数与逐题 detail、同 step 不重复；
``dist/ui_failure_surface.js`` 徽标只数 error、file 为空不计份、info/warn 有标记。
不调任何云端接口。
"""

try:  # 录题后端已迁入插件：把模块名挂回历史路径供断言复用
    from tests import editor_v2_support  # noqa: F401
except ModuleNotFoundError:  # 直接按脚本路径运行时补一次仓库根
    import sys as _sys, pathlib as _path
    _sys.path.insert(0, str(_path.Path(__file__).resolve().parents[1]))
    from tests import editor_v2_support  # noqa: F401

import asyncio
import unittest
from types import SimpleNamespace
from unittest import mock

from app.core.ingest import service
from app.core.ingest.recognize import mineru, mineru_batching, mineru_whole, shared


class MinerUFailureAggregateTest(unittest.TestCase):
    def _items(self):
        return [
            {"page_no": 1, "question": {"source": {"question_no": "1"}}},
            {"page_no": 2, "question": {"source": {"question_no": "2"}}},
            {"page_no": 3, "question": {"source": {"question_no": "3"}}},
        ]

    def _run(self, route):
        binding = SimpleNamespace(base_url="http://127.0.0.1:9", api_key="k",
                                  model="mineru")
        outcomes = [
            {"ok": False, "detail": "504 timeout"},
            {"ok": True, "markdown": "无题"},
            {"ok": True, "markdown": "有题"},
        ]
        with mock.patch.object(shared, "item_image_bytes", return_value=b"png"), \
             mock.patch.object(mineru_whole, "try_whole",
                               new=mock.AsyncMock(return_value=None)), \
             mock.patch.object(mineru_batching, "extract_in_batches",
                               return_value=outcomes), \
             mock.patch.object(service, "build_documents",
                               side_effect=[([], []), ([{"stem": "x"}], [])]), \
             mock.patch.object(shared, "merge_local",
                               side_effect=lambda doc, base: doc), \
             mock.patch.object(shared, "save_back", return_value=False):
            return asyncio.run(mineru.run("B-1", self._items(), [0, 1, 2],
                                          binding, route))

    def test_01_three_failure_kinds_aggregate_into_one_entry(self):
        route = {}
        result = self._run(route)
        self.assertEqual(result["filled"], 0)
        self.assertEqual(len(route["failures"]), 1)
        entry = route["failures"][0]
        self.assertEqual(entry["step"], "识别·MinerU")
        self.assertEqual(entry["file"], "")
        self.assertEqual(entry["page_no"], 0)
        self.assertEqual(entry["severity"], "error")
        self.assertIn("MinerU 3/3 题没回填", entry["reason"])
        self.assertIn("接口失败 1", entry["reason"])
        self.assertIn("返回无题 1", entry["reason"])
        self.assertIn("回填失败 1", entry["reason"])
        self.assertIn("第1题（P1第1题）：504 timeout", entry["detail"])
        self.assertIn("第2题（P2第2题）：返回内容解析不出题目", entry["detail"])
        self.assertIn("第3题（P3第3题）：回填失败", entry["detail"])

    def test_02_same_step_updates_instead_of_appending(self):
        route = {}
        self._run(route)
        self._run(route)
        steps = [entry["step"] for entry in route["failures"]]
        self.assertEqual(steps.count("识别·MinerU"), 1)


class FailureSurfaceStaticTest(unittest.TestCase):
    def _js(self):
        path = editor_v2_support.plugin_dir() / "dist" / "ui_failure_surface.js"
        return path.read_text(encoding="utf-8")

    def test_01_badge_counts_errors_only_and_skips_empty_file(self):
        js = self._js()
        self.assertIn("var errors = failures.filter(isError);", js)
        # 缺本地图提醒（whole_missing_local_crop）即使没有 error 也要亮徽标；两路都空才收。
        self.assertIn("if (!errors.length && !missing.length) return;", js)
        self.assertIn("if (!name) return;", js)
        self.assertIn('"识别未完成"', js)

    def test_02_info_warn_are_tagged_not_counted(self):
        js = self._js()
        self.assertIn('severity === "info" ? "已跳过"', js)
        self.assertIn('severity === "warn" ? "提醒"', js)
        self.assertIn("return isError(entry) &&", js)
        self.assertIn("if (!isError(entry)) return;", js)


if __name__ == "__main__":
    unittest.main()
