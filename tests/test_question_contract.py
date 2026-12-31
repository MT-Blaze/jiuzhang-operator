# -*- coding: utf-8 -*-
"""题目契约：dataclass 是唯一事实来源，磁盘上不再有 JSON Schema。"""

from __future__ import annotations

import unittest
from pathlib import Path

from app.core import question_contract, toml_io

ROOT = Path(__file__).resolve().parents[1]


STEM_KEY = "s_01J9Z3K4M5N6P7Q8R9S0T1V2W3"


def _document(**overrides):
    """当前 3.2 文档：题干（stem_key）与问法（prompt/ordinal）分层，无 score。"""
    document = {
        "schema_version": "3.2",
        "id": "q_01J9Z3K4M5N6P7Q8R9S0T1V2W3",
        "type": "single_choice",
        "stem_key": STEM_KEY,
        "prompt": "",
        "ordinal": 1,
        "stem": "已知 $x=1$，求 $x+1$。",
        "options": [{"key": "A", "content": "$1$"}, {"key": "B", "content": "$2$"}],
        "answer": {"kind": "choice", "choice_keys": ["B"], "final": "B"},
        "difficulty": "L1",
        "meta": {
            "created_at": "2026-10-21T20:00:00+08:00",
            "updated_at": "2026-10-21T20:00:00+08:00",
            "revision": 1,
            "status": "published",
        },
    }
    document.update(overrides)
    return document


def _legacy_document(**overrides):
    """旧 1.0/2.0/2.1 文档：缺 stem_key/prompt/ordinal，归一后应补成当前版本默认值。"""
    document = {key: value for key, value in _document().items()
                if key not in ("stem_key", "prompt", "ordinal")}
    document["schema_version"] = "2.1"
    document.update(overrides)
    return document


class QuestionContractTest(unittest.TestCase):
    def test_01_valid_document_roundtrips_as_dataclass(self) -> None:
        question = question_contract.validate(_document())
        self.assertEqual(question.id, "q_01J9Z3K4M5N6P7Q8R9S0T1V2W3")
        self.assertEqual(question.stem_key, STEM_KEY)
        self.assertEqual(question.prompt, "")
        self.assertEqual(question.ordinal, 1)
        self.assertEqual(question.options[0].key, "A")
        self.assertEqual(question.as_document(), _document())

    def test_02_seed_questions_satisfy_contract(self) -> None:
        seeds = toml_io.load(
            ROOT / "examples" / "demo_plugin" / "seed" / "questions.toml", {}
        )["questions"]
        self.assertEqual(len(seeds), 5)
        for item in seeds:
            question_contract.validate(item)

    def test_03_missing_required_and_unknown_fields_are_rejected(self) -> None:
        broken = _document()
        del broken["difficulty"]
        broken["render_cache"] = "<article/>"
        with self.assertRaises(question_contract.ContractError) as caught:
            question_contract.validate(broken)
        messages = " ".join(caught.exception.errors)
        self.assertIn("difficulty", messages)
        self.assertIn("render_cache", messages)

    def test_04_choice_answers_are_type_specific(self) -> None:
        with self.assertRaises(question_contract.ContractError):
            question_contract.validate(
                _document(answer={"kind": "choice", "choice_keys": ["A", "B"]})
            )
        with self.assertRaises(question_contract.ContractError):
            question_contract.validate(_document(options=[]))

    def test_05_images_and_extensions_keep_their_guards(self) -> None:
        with self.assertRaises(question_contract.ContractError):
            question_contract.validate(
                _document(images=[{"id": "img_a1", "role": "option",
                                   "uri": "asset://img_a1"}])
            )
        with self.assertRaises(question_contract.ContractError):
            question_contract.validate(
                _document(images=[{"id": "img_a1", "role": "stem",
                                   "uri": "https://example.org/a.png"}])
            )
        with self.assertRaises(question_contract.ContractError):
            question_contract.validate(_document(extensions={"handwriting": {}}))

    def test_06_repo_ships_no_json_schema_files(self) -> None:
        self.assertEqual(list((ROOT / "schemas").glob("*.json")), [])

    def test_07_pages_point_at_the_contract_not_a_json_schema(self) -> None:
        for name in ("index.html", "plugins.html", "settings.html"):
            source = (ROOT / "static" / name).read_text(encoding="utf-8")
            self.assertNotIn("/schemas/", source, name)
        self.assertIn("/spec/question",
                      (ROOT / "static" / "index.html").read_text(encoding="utf-8"))

    def test_08_legacy_documents_normalize_to_current(self) -> None:
        """旧 1.0/2.0/2.1/3.0/3.1 文档归一：版本升当前版本，缺省补 stem_key/prompt/ordinal 默认值。"""
        for version in ("1.0", "2.0", "2.1", "3.0", "3.1"):
            with self.subTest(schema_version=version):
                legacy = _legacy_document(schema_version=version)
                self.assertEqual(question_contract.normalize_document(legacy), _document())
                question = question_contract.validate(legacy)
                self.assertEqual(question.schema_version, question_contract.CONTRACT_VERSION)
                self.assertEqual(question.stem_key, STEM_KEY)
                self.assertEqual(question.prompt, "")
                self.assertEqual(question.ordinal, 1)

    def test_09_difficulty_accepts_l5_and_rejects_unknown_codes(self) -> None:
        """3.0 难度是 L1–L5 编码：L5 合法，L6 等未知码一律拒。"""
        self.assertEqual(
            question_contract.validate(_document(difficulty="L5")).difficulty, "L5")
        # 旧 1.0 文档的难度词只做归一：basic 升成 L1，不当作 3.0 合法编码
        self.assertEqual(
            question_contract.validate(
                _legacy_document(schema_version="1.0", difficulty="basic")
            ).difficulty,
            "L1",
        )
        for bad in ("L6", "L0", "basic2"):
            with self.subTest(difficulty=bad):
                with self.assertRaises(question_contract.ContractError):
                    question_contract.validate(_document(difficulty=bad))

    def test_10_score_field_is_rejected(self) -> None:
        """契约已删 score：文档根上再出现 score 即未知字段，必须拒收。"""
        with self.assertRaises(question_contract.ContractError) as caught:
            question_contract.validate(_document(score=5))
        self.assertIn("score", " ".join(caught.exception.errors))

    def test_11_legacy_document_never_gains_solutions_key(self) -> None:
        """不传 solutions 的旧文档输出逐字不变。"""
        question = question_contract.validate(_document(solution="移项得 $x=1$。"))
        self.assertIsNone(question.solutions)
        rendered = question.as_document()
        self.assertEqual(rendered["solution"], "移项得 $x=1$。")
        self.assertNotIn("solutions", rendered)

    def test_12_solutions_roundtrip_with_titles_and_primary(self) -> None:
        document = _document(
            solution="配方法：$(x-1)^2+1$。",
            solutions=[
                {"title": "解法二", "content": "导数法：$f'(x)=2x-2$。", "is_primary": False},
                {"title": " 解法一 ", "content": "配方法：$(x-1)^2+1$。", "is_primary": True},
            ],
        )
        question = question_contract.validate(document)
        self.assertEqual(question.solution, "配方法：$(x-1)^2+1$。")
        self.assertEqual([item.title for item in question.solutions], ["解法二", "解法一"])
        self.assertEqual([item.is_primary for item in question.solutions], [False, True])
        rendered = question.as_document()
        self.assertEqual(rendered["solution"], question.solution)
        self.assertEqual(rendered["solutions"][0]["title"], "解法二")
        self.assertEqual(question_contract.validate(rendered).as_document(), rendered)

    def test_13_solutions_derive_primary_from_solution_or_first(self) -> None:
        derived = question_contract.validate(_document(solutions=[
            {"content": "第一种"},
            {"content": "第二种"},
        ]))
        self.assertEqual(derived.solution, "第一种")
        self.assertEqual([item.is_primary for item in derived.solutions], [True, False])

        matched = question_contract.validate(_document(
            solution="第二种",
            solutions=[{"content": "第一种"}, {"content": "第二种"}],
        ))
        self.assertEqual(matched.solution, "第二种")
        self.assertEqual([item.is_primary for item in matched.solutions], [False, True])

    def test_14_solutions_validation_guards(self) -> None:
        bad_documents = [
            _document(solutions=[{"content": ""}]),
            _document(solutions=[{"content": "   "}]),
            _document(solutions=[{"content": "x", "title": "t" * 81}]),
            _document(solutions=[{"content": "a", "is_primary": True},
                                 {"content": "b", "is_primary": True}]),
            _document(solution="甲", solutions=[{"content": "乙"}]),
            _document(solution="甲", solutions=[]),
            _document(solutions=[{"content": "x%d" % index} for index in range(9)]),
            _document(solutions=[{"content": "x", "is_primary": "yes"}]),
        ]
        for document in bad_documents:
            with self.subTest(document=document.get("solutions")):
                with self.assertRaises(question_contract.ContractError):
                    question_contract.validate(document)

    def test_15_long_text_answer_final_matches_content_limit(self) -> None:
        long_text = "答" * 3000
        document = _document(
            type="fill_blank",
            answer={"kind": "text", "content": long_text, "final": long_text},
        )
        document.pop("options")
        question = question_contract.validate(document)
        self.assertEqual(question.answer.final, long_text)


if __name__ == "__main__":
    unittest.main()
