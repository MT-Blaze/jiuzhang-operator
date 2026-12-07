# -*- coding: utf-8 -*-
"""解析开工时刻（2026-12-07 批次卡第 2 版）：卡片上的日期取它，不取建批次时刻。

一次拖 20 个文件时，批次是在**同一个请求里**一口气立起来的（``created_at`` 只差
零点几秒），真正开始解析却要排队一个一个来——`run_ingest_jobs` 的第一句
``progress`` 是「开始解析 <文件名>」，它立刻经 ``save_route`` 落进 ``set_batch_route``。
于是「第一次落盘路由」就是开工那一刻，刻度钉进 ``route_json.started_at``：

- 只钉第一次：之后整份快照重写（识别心跳、失败账、收口）必须原样带回来；
- 载体是既有的 ``route_json`` 列，**不加列、不升 schema**；
- 卡片多一个 ``parse_started_at`` 键（老批次与不经解析通道立起来的批次给空串，
  前端退回 ``created_at``）；
- 显示只到「日」，排序仍按这里的秒级完整时刻比。

运行：``.venv/Scripts/python.exe -m unittest tests.test_batch_parse_started``
"""

from __future__ import annotations

try:  # 录题后端已迁入插件：把模块名挂回历史路径供断言复用
    from tests import editor_v2_support  # noqa: F401
except ModuleNotFoundError:  # 直接按脚本路径运行时补一次仓库根
    import sys as _sys, pathlib as _path
    _sys.path.insert(0, str(_path.Path(__file__).resolve().parents[1]))
    from tests import editor_v2_support  # noqa: F401

import os
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

from app.core import wire
from app.core.pending.batch import bank_batches, batches
from app.core.pending.db import connect

STAMP = "2026-01-15T09:00:00+08:00"


def _doc(stem: str) -> dict:
    """一道合契约的选择题：只换题干，够 save_draft 真落一条行。"""
    return {
        "type": "single_choice",
        "stem_key": "s_parse_started_" + str(len(stem)),
        "prompt": "",
        "stem": stem,
        "options": [{"key": "A", "content": "$0$"}, {"key": "B", "content": "$1$"}],
        "answer": {"kind": "choice", "choice_keys": ["A"], "final": "A"},
        "solution": "解析：按定义直接计算。",
        "difficulty": "L1",
        "grade": "高三",
        "tags": ["开工时刻探针"],
        "source": {"paper_title": "开工时刻卷", "question_no": "1", "year": 2024,
                   "exam_type": "一模"},
    }


class _PendingIsolated(unittest.TestCase):
    """临时数据目录：真库真写，绝不触老师工作区的一个字节。"""

    def setUp(self) -> None:
        # 解析侧的后台线程与库缓存可能还攥着文件句柄：Windows 上删不掉就留着，
        # 临时目录由系统回收，绝不因为清目录把一条用例判红。
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.root = Path(self.tmp.name)
        self.data = self.root / "data"
        self.data.mkdir(parents=True)
        self._saved = (os.environ.get("JZO_DATA_DIR"),
                       os.environ.get("JZO_PLUGINS_DIR"))
        os.environ["JZO_DATA_DIR"] = str(self.data)
        os.environ["JZO_PLUGINS_DIR"] = str(self.root / "plugins")

    def tearDown(self) -> None:
        for key, value in zip(("JZO_DATA_DIR", "JZO_PLUGINS_DIR"), self._saved):
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self.tmp.cleanup()

    def _new_batch(self) -> str:
        return bank_batches.create_batch(source_name="开工时刻卷.pdf")["batch_id"]

    def _card(self, batch_id: str) -> dict:
        for card in batches.batch_list()["batches"]:
            if card["batch_id"] == batch_id:
                return card
        raise AssertionError("批次不在列表里：" + batch_id)

    def _route(self, batch_id: str) -> dict:
        con = connect()
        try:
            row = batches.batch_row(con, batch_id)
        finally:
            con.close()
        return batches.read_route(row)


class ParseStartedAtTest(_PendingIsolated):

    def test_01_first_route_write_stamps_the_start_and_shows_on_both_cards(self) -> None:
        """第一次落盘路由＝开工那一刻：库里钉住，列表卡片与 save_draft 回执都给得出来。"""
        batch_id = self._new_batch()
        self.assertEqual(self._card(batch_id)["parse_started_at"], "",
                         "还没开工就不许先编一个时刻")
        saved = bank_batches.set_batch_route(batch_id, {"phase": "parsing", "done": False,
                                                        "progress": [{"seq": 1, "text": "开始解析 开工时刻卷.pdf"}]})
        stamp = saved["batch"]["parse_started_at"]
        self.assertTrue(stamp, "第一次落盘路由必须把开工时刻钉住")
        # 是真正的本地时刻（带偏移量），不是随便一串字。
        parsed = datetime.fromisoformat(stamp)
        self.assertIsNotNone(parsed.utcoffset(), "开工时刻要带时区偏移")
        self.assertEqual(self._card(batch_id)["parse_started_at"], stamp,
                         "列表卡片与回执必须同出一个刻度")
        self.assertEqual(self._route(batch_id)["started_at"], stamp,
                         "刻度落在 route_json.started_at 上（零 schema 迁移）")
        self.assertEqual(self._route(batch_id)["progress"][0]["seq"], 1,
                         "开工那一条过程流水照样留着")

    def test_02_later_snapshots_never_move_the_stamp(self) -> None:
        """整份快照重写（心跳 / 失败账 / 收口）不许把开工时刻往后推。"""
        batch_id = self._new_batch()
        first = bank_batches.set_batch_route(batch_id, {"started_at": STAMP})["batch"]
        for snapshot in ({"phase": "parsing", "recognize_progress": {"done": 3, "total": 9}},
                         {"phase": "done", "done": True, "failures": [
                             {"file": "开工时刻卷.pdf", "step": "识别", "reason": "探针"}]}):
            card = bank_batches.set_batch_route(batch_id, snapshot)["batch"]
            self.assertEqual(card["parse_started_at"], STAMP, "开工时刻被快照重写改掉了")
        self.assertEqual(first["parse_started_at"], STAMP)
        self.assertEqual(self._card(batch_id)["parse_started_at"], STAMP)
        self.assertEqual(self._route(batch_id)["started_at"], STAMP)

    def test_03_caller_may_carry_the_stamp_itself(self) -> None:
        """解析侧自己带 started_at 也认：谁先到用谁，之后一律以库里的为准。"""
        batch_id = self._new_batch()
        card = bank_batches.set_batch_route(batch_id, {"started_at": STAMP})["batch"]
        self.assertEqual(card["parse_started_at"], STAMP)
        # 载荷里带一个更晚的时刻也不许改：库里已经钉住的那一个才算数。
        later = bank_batches.set_batch_route(
            batch_id, {"started_at": "2026-02-01T10:00:00+08:00"})["batch"]
        self.assertEqual(later["parse_started_at"], STAMP)

    def test_04_batches_without_parsing_report_empty_not_a_made_up_time(self) -> None:
        """不经解析通道立起来的批次（暂存一道题 / 老批次）给空串，前端才退得回 created_at。"""
        saved = bank_batches.create_batch(source_name="没解析过.pdf")
        batch_id = saved["batch_id"]
        self.assertEqual(saved["batch"]["parse_started_at"], "")
        from app.core.pending import service as pending

        # 落池会顺手起一条「落池即扫」的后台线程：它会攥着 pending.db 不放，
        # 与「读完就关」的本用例无关，这里把线程按死在「起了但不跑」上。
        with mock.patch.object(pending, "threading") as threaded:
            threaded.Thread.return_value.start.return_value = None
            pending.save_draft([{"question": _doc("开工时刻题")}], batch_id=batch_id)
        card = self._card(batch_id)
        self.assertEqual(card["parse_started_at"], "", "没开工就是空串，不许拿 created_at 冒充")
        self.assertTrue(card["created_at"], "建批次时刻照旧在，前端拿它兜底")

    def test_05_card_keys_stay_additive(self) -> None:
        """新键只是加：既有 15 键一个不少、一个不改名换型。"""
        batch_id = self._new_batch()
        card = bank_batches.set_batch_route(batch_id, {"started_at": STAMP})["batch"]
        for key in ("batch_id", "label", "created_at", "updated_at", "source_backup",
                    "source_name", "meta", "approved_count", "total", "pending_count",
                    "done", "page_only", "scan_batch", "page_count", "dedupe", "route",
                    "parse_started_at"):
            self.assertIn(key, card, "卡片缺键：" + key)
        self.assertIsInstance(card["parse_started_at"], str)
        self.assertIsInstance(card["route"], dict)


if __name__ == "__main__":
    unittest.main()