"""公共字段 body（考试主体）落进题目 source 的回归。

现象（2026-12-06）：批次公共数据里填了 ``body``（如「哈师大附中」），池子里的题与
入库后的题 ``source`` 里都没有这一格。探针 ``tools/editor_probe.py`` 里那条
「改公共字段，这一批的题立刻同步 sources」因此判红。

本模块钉住**后端这一段**的事实与边界：

1. 契约的 ``Source`` 白名单本来就有 ``body``（``question_contract_source.py``
    的 ``from_document`` 白名单 + ``body`` 上限 64），不需要 extensions、更不需要改契约；
2. ``apply_meta_to_document`` 会把 ``meta["body"]`` 写进 ``source.body``，
   池内文档与入库文档都能原样读回；
3. PATCH 语义：没带 body 的改元数据不会抹掉它；**带了空串才是清空**——这正是探针
   那个场景丢值的地方（前端失焦把主体输入框清空后，下一帧把 ``body: ""`` 发上来）。

运行：``.venv/Scripts/python.exe -m unittest tests.test_pending_meta_body``
"""

from __future__ import annotations

try:  # 录题后端已迁入插件：把模块名挂回历史路径供断言复用
    from tests import editor_v2_support  # noqa: F401
except ModuleNotFoundError:  # 直接按脚本路径运行时补一次仓库根
    import sys as _sys, pathlib as _path
    _sys.path.insert(0, str(_path.Path(__file__).resolve().parents[1]))
    from tests import editor_v2_support  # noqa: F401

import json
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.config import plugin_source_root  # noqa: E402

PLUGIN_SOURCE_DIR = plugin_source_root() or (ROOT / "plugins")
PLUGIN_ID = "org.jiuzhang.bank-engine"
BODY = "哈师大附中"


def _dump(name: str, value: object) -> None:
    """把关键 JSON 打到 stdout（验收要贴原文，不贴摘要）。"""
    print(name + "=" + json.dumps(value, ensure_ascii=False, sort_keys=True))


def _doc() -> dict:
    return {
        "type": "fill_blank",
        "stem": "已知 $x^2-4=0$，求它的正根。",
        "difficulty": "L2",
        "answer": {"kind": "text", "content": "$x=2$", "final": "2"},
        "solution": "由 $x^2=4$ 得正根为 $2$。",
    }


class SourceContractBodyTest(unittest.TestCase):
    """契约层：source.body 是白名单内的合法字段，写进去不会被判不合规。"""

    def test_source_whitelist_keeps_body(self) -> None:
        from app.core.question_contract import Source

        errors: list[str] = []
        source = Source.from_document({"body": BODY}, "source", errors)
        _dump("CONTRACT_SOURCE_BODY", source.body)
        self.assertEqual(errors, [])
        self.assertEqual(source.body, BODY)
        self.assertEqual(source.as_document().get("body"), BODY)

    def test_document_with_source_body_validates(self) -> None:
        from app.core.question_contract import validate

        document = {
            "schema_version": "3.0",
            "id": "q_bodycontract0001",
            "stem_key": "s_bodycontract0001",
            "type": "fill_blank",
            "prompt": "",
            "ordinal": 1,
            "stem": "已知 $x^2-4=0$，求它的正根。",
            "difficulty": "L2",
            "answer": {"kind": "text", "content": "$x=2$", "final": "2"},
            "meta": {"created_at": "2026-12-06T00:00:00+08:00",
                     "updated_at": "2026-12-06T00:00:00+08:00",
                     "revision": 1, "status": "draft"},
            "source": {"body": BODY, "paper_title": "哈师大附中2026届高三月考数学"},
        }
        question = validate(document)
        self.assertIsNotNone(question.source)
        _dump("VALIDATED_SOURCE", question.source.as_document())
        self.assertEqual(question.source.body, BODY)


class PendingMetaBodyTest(unittest.TestCase):
    """服务层：真编辑器后端 + 真题库引擎（临时数据目录，绝不碰用户 data/）。"""

    def setUp(self) -> None:
        from app.core.config import settings
        from app.core.pending import db, service
        from tests import bank_v2_support as bank

        self.settings = settings
        self.db = db
        self.service = service
        self.bank = bank
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self._saved = (os.environ.get("JZO_DATA_DIR"), os.environ.get("JZO_PLUGINS_DIR"),
                       os.environ.get("JZO_POOL_ADMIT_DISABLED"), settings.workspace_id)
        os.environ["JZO_DATA_DIR"] = self.tmp.name
        os.environ["JZO_PLUGINS_DIR"] = str(PLUGIN_SOURCE_DIR)
        os.environ["JZO_POOL_ADMIT_DISABLED"] = "1"
        settings.workspace_id = None
        self.addCleanup(self._restore_env)
        self.provider = bank.install()
        self.addCleanup(bank.uninstall)
        # 收尾顺序（LIFO）：先等后台初查线程收口，再注销 provider——否则线程会在
        # provider 已经下线之后去调 bank_rows_snapshot，白打一条失败日志。
        self.addCleanup(self._settle_dedupe_threads)

    def _restore_env(self) -> None:
        for key, value in zip(("JZO_DATA_DIR", "JZO_PLUGINS_DIR",
                               "JZO_POOL_ADMIT_DISABLED"),
                              self._saved[:3]):
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self.settings.workspace_id = self._saved[3]

    def _settle_dedupe_threads(self, timeout: float = 20.0) -> None:
        stragglers = [t for t in threading.enumerate()
                      if getattr(t, "name", "") == "jzo-dedupe-warm"]
        deadline = time.monotonic() + timeout
        for thread in stragglers:
            thread.join(max(0.1, deadline - time.monotonic()))

    def _draft(self) -> tuple[str, str]:
        saved = self.service.save_draft([{"question": _doc()}],
                                        source_name="2026届高三月考数学.pdf")
        return str(saved["batch_id"]), str(saved["saved_ids"][0])

    def _meta(self, **extra: object) -> dict:
        meta = {"body": BODY, "year": 2026, "region": "黑龙江",
                "exam_type": "月考", "grade": "高三", "subject": "数学",
                "month": 3, "mock_round": 1}
        meta.update(extra)
        return meta

    def _pool_source(self, pending_id: str) -> dict:
        item = self.service.get_pending(pending_id)
        return dict(item["question"].get("source") or {})

    def test_pool_document_keeps_body_in_source(self) -> None:
        batch_id, pending_id = self._draft()
        self.service.set_batch_meta(batch_id, self._meta())
        source = self._pool_source(pending_id)
        _dump("POOL_SOURCE", source)
        self.assertEqual(source.get("body"), BODY)

    def test_unrelated_meta_edit_keeps_body(self) -> None:
        batch_id, pending_id = self._draft()
        self.service.set_batch_meta(batch_id, self._meta())
        # PATCH 语义：没带 body 的改字段不是清空。
        self.service.set_batch_meta(batch_id, {"month": 5})
        source = self._pool_source(pending_id)
        _dump("POOL_SOURCE_AFTER_PATCH", source)
        self.assertEqual(source.get("body"), BODY)
        self.assertEqual(source.get("month"), 5)

    def test_approved_document_keeps_body_in_source(self) -> None:
        batch_id, pending_id = self._draft()
        self.service.set_batch_meta(batch_id, self._meta())
        result = self.service.approve(pending_id, PLUGIN_ID, force=True)
        question = self.bank.get_question(PLUGIN_ID, result["question_id"])
        source = dict(question.get("source") or {})
        _dump("BANK_SOURCE", source)
        self.assertEqual(source.get("body"), BODY)
        self.assertEqual(source.get("exam_type"), "月考")
        self.assertEqual(source.get("year"), 2026)

    def test_later_body_fills_approved_question(self) -> None:
        """先入库、后补主体：sync_approved_sources 要把 body 补写进主库那一份。"""
        batch_id, pending_id = self._draft()
        self.service.set_batch_meta(batch_id, {"year": 2026, "exam_type": "月考"})
        result = self.service.approve(pending_id, PLUGIN_ID, force=True)
        before = dict(self.bank.get_question(PLUGIN_ID, result["question_id"]).get("source") or {})
        _dump("BANK_SOURCE_BEFORE_BODY", before)
        self.assertNotIn("body", before)
        self.service.set_batch_meta(batch_id, {"body": BODY})
        after = dict(self.bank.get_question(PLUGIN_ID, result["question_id"]).get("source") or {})
        _dump("BANK_SOURCE_AFTER_BODY", after)
        self.assertEqual(after.get("body"), BODY)

    def test_explicit_empty_body_clears_source_body(self) -> None:
        """PATCH 契约：显式空串 = 老师清空。

        这条不是「功能」，是把边界钉死：前端只要在主体框已经空掉之后再同步一次，
        后端就会照契约把 source.body 摘掉。探针里丢 body 正是这一条被触发
        （``dist/ui_meta_school.js`` 的失焦 clear() 把输入框清空）。
        """
        batch_id, pending_id = self._draft()
        self.service.set_batch_meta(batch_id, self._meta())
        self.service.set_batch_meta(batch_id, {"body": ""})
        source = self._pool_source(pending_id)
        _dump("POOL_SOURCE_AFTER_CLEAR", source)
        self.assertNotIn("body", source)


if __name__ == "__main__":
    unittest.main()
