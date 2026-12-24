"""待审池一题多解端到端：存待审保留多解 → 入库落主库多行 → 多解题合并为解析。

运行：``.venv/Scripts/python.exe -m unittest tests.test_pending_multi_solution``
"""

from __future__ import annotations

import unittest

from tests.test_pending_pool import PLUGIN_ID, PoolCase, _doc, _other_doc


def _multi_doc(stem: str, **overrides):
    document = _doc(stem=stem)
    document.pop("solution", None)
    document["solutions"] = [
        {"title": "解法一", "content": "由韦达定理，两根之和为 $5$。", "is_primary": True},
        {"title": "解法二", "content": "设两根为 $2,3$，$2+3=5$。", "is_primary": False},
    ]
    document.update(overrides)
    return document


class PendingMultiSolutionTest(PoolCase):
    def test_01_save_draft_keeps_all_solutions_and_approve_to_bank(self) -> None:
        document = _multi_doc("一题多解入库题：已知 $x^2-5x+6=0$，求两根之和（　　）。")
        saved = self.service.save_draft(
            [{"question": document}], source_name="多解卷.docx")
        self._settle_dedupe_threads()
        pending_id = saved["saved_ids"][0]
        item = self.service.get_pending(pending_id)
        stored = item["question"]
        self.assertEqual([entry["title"] for entry in stored["solutions"]],
                         ["解法一", "解法二"])
        self.assertEqual(stored["solution"], "由韦达定理，两根之和为 $5$。")

        result = self.service.approve(pending_id, PLUGIN_ID, engine=True)
        created = self.bank.get_question(PLUGIN_ID, result["question_id"])
        self.assertIn("韦达定理", created["solution"])
        self.assertEqual(created["solutions"][0]["content"], created["solution"])
        self.assertEqual([entry["title"] for entry in created["solutions"]],
                         ["解法一", "解法二"])
        self.assertEqual([entry["is_primary"] for entry in created["solutions"]],
                         [True, False])

    def test_02_merge_solution_appends_structured_entry_when_main_is_multi(self) -> None:
        stem = "多解合并题：已知 $x^2-5x+6=0$，求两根之和（　　）。"
        _batch0, first_ids = self._draft(_multi_doc(stem), hold_admit=True)
        main_id = self.service.approve(
            first_ids[0], PLUGIN_ID, engine=True)["question_id"]
        incoming = _doc(stem=stem, solution="配方法：$x^2-5x+6=(x-2)(x-3)$。")
        _batch_id, pending_ids = self._draft(incoming, hold_admit=True)

        merged = self.service.approve(
            pending_ids[0], PLUGIN_ID, action="merge_solution")
        self.assertEqual(merged["question_id"], main_id)
        self.assertTrue(merged["merged_solution"])
        question = self.bank.get_question(PLUGIN_ID, main_id)
        self.assertEqual([entry["title"] for entry in question["solutions"]],
                         ["解法一", "解法二", "解法三"])
        self.assertEqual(question["solutions"][0]["content"], question["solution"],
                         "主解正文不许被新解析覆盖")
        self.assertIn("配方法", question["solutions"][2]["content"])
        self.assertEqual(question["solutions"][2]["is_primary"], False)

    def test_03_overwrite_keeps_incoming_multi_solutions(self) -> None:
        stem = "多解覆盖题：已知 $x^2-5x+6=0$，求两根之和（　　）。"
        _batch0, first_ids = self._draft(_doc(stem=stem), hold_admit=True)
        main_id = self.service.approve(
            first_ids[0], PLUGIN_ID, engine=True)["question_id"]
        incoming = _multi_doc(stem)
        _batch_id, pending_ids = self._draft(incoming, hold_admit=True)
        result = self.service.approve(
            pending_ids[0], PLUGIN_ID, action="overwrite")
        self.assertEqual(result["question_id"], main_id)
        question = self.bank.get_question(PLUGIN_ID, main_id)
        self.assertEqual([entry["title"] for entry in question["solutions"]],
                         ["解法一", "解法二"])
        self.assertEqual(question["solutions"][0]["content"], question["solution"])

    def test_04_pool_add_solution_structured(self) -> None:
        stem = "多解重题池题：已知 $x^2-5x+6=0$，求两根之和（　　）。"
        main_id = self._seed_bank(_multi_doc(stem))[0]
        pool_id = "pool_multi_0001"
        self._insert_row(pool_id, "item_multi_0001", "certain", 100)
        self._set_doc(pool_id, _doc(stem=stem, solution="第三解：直接观察得 5。"))
        result = self.pool.add_solution(pool_id)
        self.assertEqual(result["main_id"], main_id)
        question = self.bank.get_question(PLUGIN_ID, main_id)
        self.assertEqual([entry["title"] for entry in question["solutions"]],
                         ["解法一", "解法二", "解法三"])
        self.assertIn("第三解", question["solutions"][2]["content"])
        self.assertEqual(question["solution"], question["solutions"][0]["content"])

    def test_05_pool_source_edit_accepts_solutions(self) -> None:
        from app.core import wire
        from app.core.pending.pool import source as pool_source

        pool_id = "pool_multi_source_01"
        self._insert_row(pool_id, "item_multi_source", "certain", 100)
        self._set_doc(pool_id, _multi_doc("池内多解题"))
        result = pool_source.update_document(pool_id, {
            "solutions": [
                {"title": "解法一", "content": "改后主解", "is_primary": True},
                {"title": "解法二", "content": "改后次解", "is_primary": False},
            ]
        })
        self.assertTrue(result["ok"])
        stored = wire.loads(self._pool_raw(pool_id)["doc_json"])
        self.assertEqual([entry["title"] for entry in stored["solutions"]],
                         ["解法一", "解法二"])
        self.assertEqual(stored["solution"], "改后主解")
        self.assertIn("solutions", result["changed"])


if __name__ == "__main__":
    unittest.main()
