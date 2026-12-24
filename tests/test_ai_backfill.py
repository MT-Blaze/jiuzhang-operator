"""AI 整卷回填（2026-12-20）：分块提取 + 两段提示词 + 校验兜底 + token 记账。

全部用假 ``_call_model``，不出网、不碰真实 data/。覆盖：
1. 正常题号/题型/字段契约与难度/模块/知识点两步提示词映射；
2. 长卷按 8 题分块并行调用并按题号合并；
3. 截断/坏 JSON 的重试与按题号二分；
4. 校验失败单题回退本地规则、整卷失败回退本地规则；
5. token usage 写入 route.stats.ai_usage。
运行：``.venv/Scripts/python.exe -m unittest tests.test_ai_backfill``
"""

from __future__ import annotations

try:  # 录题后端已迁入插件：把模块名挂回历史路径供断言复用
    from tests import editor_v2_support  # noqa: F401
except ModuleNotFoundError:  # 直接按脚本路径运行时补一次仓库根
    import sys as _sys, pathlib as _path
    _sys.path.insert(0, str(_path.Path(__file__).resolve().parents[1]))
    from tests import editor_v2_support  # noqa: F401

import json
import re
import unittest
from types import SimpleNamespace
from unittest import mock

from app.core.ingest.recognize import (ai_backfill, mineru_extract,
                                       mineru_whole, shared as recognize_shared)

CATALOG = {
    "modules": [
        {"code": "set_logic", "name": "集合与常用逻辑用语"},
        {"code": "function_derivative", "name": "函数与导数"},
    ],
    "knowledge_points": [
        {"id": "kp_set_1", "code": "kp_set_1", "name": "集合的交并补运算",
         "module_codes": ["set_logic"]},
        {"id": "kp_set_2", "code": "kp_set_2", "name": "充分条件与必要条件",
         "module_codes": ["set_logic"]},
        {"id": "kp_fn_1", "code": "kp_fn_1", "name": "函数的奇偶性",
         "module_codes": ["function_derivative"]},
        {"id": "kp_fn_2", "code": "kp_fn_2", "name": "二次函数的图象",
         "module_codes": ["function_derivative"]},
    ],
    "difficulties": [
        {"code": "L1", "name": "概念理解", "description": "直接辨析概念",
         "ai_prompt": "只辨概念"},
        {"code": "L2", "name": "规范熟练", "description": "套公式计算",
         "ai_prompt": "套公式"},
        {"code": "L3", "name": "性质应用", "description": "同节用性质",
         "ai_prompt": "同节性质"},
        {"code": "L4", "name": "综合迁移", "description": "跨节综合",
         "ai_prompt": "跨节"},
        {"code": "L5", "name": "融合创新", "description": "新定义构造",
         "ai_prompt": "新定义"},
    ],
}

MARKDOWN = (
    "# 测试中学 2024-2025 学年度期末考试\n\n# 数学\n\n"
    "考生注意：\n\n"
    "1.本试卷满分 150 分，考试时间 120 分钟.\n\n"
    "2.答题前，考生务必用黑色签字笔填写清楚.\n\n"
    "## 一、选择题：本题共1小题\n\n"
    "1. 已知 $x+1=2$，则 $x=$ （ ）A.1 B.2 C.3 D.4\n\n"
    "## 二、多选题：本题共1小题\n\n"
    "2. 下列说法正确的是（ ）A.甲 B.乙 C.丙 D.丁\n\n"
    "## 三、填空题：本题共1小题\n\n"
    "3. 已知 a、b、c 为三角形三边，则 $a+b>$ \\_\\_\\_\\_.\n\n"
    "## 四、解答题：本题共1小题\n\n"
    "4. 已知函数 $f(x)=x^2$，（1）求 $f(1)$；（2）证明 $f(x)$ 为偶函数.\n\n"
    "# 测试中学 2024-2025 学年度期末考试\n\n# 数学\n\n"
    "考生注意：\n\n"
    "1.本试卷满分 150 分，考试时间 120 分钟.\n\n"
    "## 一、选择题：本题共1小题\n\n"
    "1. 已知 $x+1=2$，则 $x=$ （ ）A.1 B.2 C.3 D.4\n\n"
    "【答案】A\n\n【解析】由 $x+1=2$ 得 $x=1$.\n\n"
    "## 二、多选题：本题共1小题\n\n"
    "2. 下列说法正确的是（ ）A.甲 B.乙 C.丙 D.丁\n\n"
    "【答案】AC\n\n【解析】由条件可得甲和丙正确.\n\n"
    "## 三、填空题：本题共1小题\n\n"
    "3. 已知 a、b、c 为三角形三边，则 $a+b>$ \\_\\_\\_\\_.\n\n"
    "【答案】3\n\n【解析】由三角形两边之和大于第三边.\n\n"
    "## 四、解答题：本题共1小题\n\n"
    "4. 已知函数 $f(x)=x^2$，（1）求 $f(1)$；（2）证明 $f(x)$ 为偶函数.\n\n"
    "【答案】（1）1；（2）证明见解析\n\n【解析】由 $f(1)=1$，且 $f(-x)=f(x)$ 可证.\n"
)


def _records_4() -> dict[int, dict]:
    return {
        1: {"question_no": 1, "type": "single_choice",
            "stem": "已知 $x+1=2$，则 $x=$ （ ）",
            "options": [{"key": "A", "content": "1"}, {"key": "B", "content": "2"},
                        {"key": "C", "content": "3"}, {"key": "D", "content": "4"}],
            "answer": "A", "answer_keys": ["A"],
            "solution": "由 $x+1=2$ 得 $x=1$.",
            "difficulty": "L2", "module_code": "set_logic"},
        2: {"question_no": 2, "type": "multiple_choice",
            "stem": "下列说法正确的是（ ）",
            "options": [{"key": "A", "content": "甲"}, {"key": "B", "content": "乙"},
                        {"key": "C", "content": "丙"}, {"key": "D", "content": "丁"}],
            "answer": "AC", "answer_keys": ["A", "C"],
            "solution": "由条件可得甲和丙正确.",
            "difficulty": "L2", "module_code": "set_logic"},
        3: {"question_no": 3, "type": "fill_in_blank",
            "stem": "已知 a、b、c 为三角形三边，则 $a+b>$ \\_\\_\\_\\_.",
            "options": [], "answer": "3", "answer_keys": [],
            "solution": "由三角形两边之和大于第三边.",
            "difficulty": "L1", "module_code": "set_logic"},
        4: {"question_no": 4, "type": "proof",
            "stem": "已知函数 $f(x)=x^2$，（1）求 $f(1)$；（2）证明 $f(x)$ 为偶函数.",
            "options": [], "answer": "（1）1；（2）证明见解析", "answer_keys": [],
            "solution": "由 $f(1)=1$，且 $f(-x)=f(x)$ 可证.",
            "difficulty": "L3", "module_code": "function_derivative"},
    }


def _binding() -> SimpleNamespace:
    return SimpleNamespace(api_key="k", base_url="https://ai.test/v1",
                           model="mock-model", name="Mock", reasoning_effort="",
                           task="solve", is_configured=True)


def _parse_numbers(user: str) -> list[int]:
    match = re.search(r"本次只输出以下题号.*?：([0-9、]+)。", user)
    return [int(token) for token in match.group(1).split("、")] if match else []


def _extraction_result(records: dict[int, dict], content: str | None = None, *,
                       finish: str = "stop", prompt: int = 1000,
                       completion: int = 2000, hit: int = 200,
                       miss: int = 800) -> dict:
    if content is None:
        content = json.dumps({"questions": list(records.values())},
                             ensure_ascii=False)
    return {"content": content, "finish_reason": finish,
            "usage": {"prompt_tokens": prompt, "completion_tokens": completion},
            "cache": {"hit_tokens": hit, "miss_tokens": miss},
            "model": "mock-model"}


def _knowledge_result(payload: dict, *, prompt: int = 200,
                      completion: int = 50) -> dict:
    rows = []
    for item in payload.get("questions") or []:
        cands = item.get("knowledge_candidates") or []
        rows.append({"question_no": item.get("question_no"),
                     "knowledge_points": [cands[0]["id"]] if cands else []})
    return _extraction_result({}, json.dumps({"questions": rows}, ensure_ascii=False),
                              prompt=prompt, completion=completion,
                              hit=40, miss=prompt - 40)


class NormalBackfillTest(unittest.IsolatedAsyncioTestCase):
    async def test_01_normal_mapping_two_step_prompts_and_usage(self) -> None:
        records = _records_4()
        calls: list[dict] = []

        async def fake_call(binding, system, user, spot, semaphore):
            calls.append({"spot": spot, "system": system, "user": user})
            if spot.startswith("知识点"):
                payload = json.loads(user.split("\n", 1)[1])
                return _knowledge_result(payload)
            wanted = _parse_numbers(user) or sorted(records)
            return _extraction_result({n: records[n] for n in wanted})

        route: dict = {}
        with mock.patch.object(ai_backfill, "_resolve_binding", return_value=_binding()), \
                mock.patch.object(ai_backfill, "_call_model", side_effect=fake_call):
            result = await ai_backfill.extract(
                MARKDOWN, expected_numbers=[1, 2, 3, 4],
                local_kinds={1: "single_choice", 2: "multiple_choice",
                             3: "fill_blank", 4: "solution"},
                route=route, label="B-TEST", catalog=CATALOG)

        self.assertEqual(sorted(result["records"]), [1, 2, 3, 4])
        self.assertEqual(result["calls"], 2)
        self.assertEqual(result["knowledge_calls"], 1)
        self.assertEqual(result["knowledge_filled"], 4)
        self.assertEqual(result["usage"]["prompt_tokens"], 1200)
        self.assertEqual(result["usage"]["completion_tokens"], 2050)
        self.assertEqual(result["usage"]["total_tokens"], 3250)
        self.assertEqual(result["usage"]["cache_hit_tokens"], 240)
        self.assertEqual(result["usage"]["cache_miss_tokens"], 960)
        self.assertEqual(route["stats"]["ai_usage"], result["usage"])
        self.assertEqual(route["stats"]["ai_backfill"]["knowledge_calls"], 1)
        self.assertTrue(any("第 4 题：题型按大题标题归一：proof→solution" in note
                            for note in result["warnings"]), result["warnings"])
        self.assertEqual(result["records"][3]["type"], "fill_blank")
        self.assertEqual(result["records"][4]["type"], "solution")
        self.assertEqual(result["records"][1]["difficulty"], "L2")
        self.assertEqual(result["records"][1]["module_code"], "set_logic")
        self.assertTrue(result["records"][1]["knowledge_point_ids"])

        extraction_calls = [call for call in calls if not call["spot"].startswith("知识点")]
        knowledge_calls = [call for call in calls if call["spot"].startswith("知识点")]
        self.assertEqual(len(extraction_calls), 1)
        self.assertEqual(len(knowledge_calls), 1)
        extraction = extraction_calls[0]
        self.assertIn("set_logic", extraction["system"])
        self.assertIn("L1", extraction["system"])
        self.assertNotIn("__MODULE_BLOCK__", extraction["system"])
        self.assertNotIn("__DIFFICULTY_BLOCK__", extraction["system"])
        self.assertNotIn("kp_set_1", extraction["system"],
                         "提取块不提知识点，全量词表不进提取提示词")
        self.assertNotIn("考生注意", extraction["user"])
        self.assertEqual(knowledge_calls[0]["system"],
                         ai_backfill.load_prompt("whole_knowledge"))
        self.assertTrue(ai_backfill.load_prompt("whole_extract_meta"))

        from app.core.ingest.intake import text as intake_text

        for number, record in sorted(result["records"].items()):
            document, _option_refs, _stem_refs = ai_backfill.build_base(
                record, number, record["type"])
            intake_text.apply_entry(document, ai_backfill.entry_of(record), [])
            self.assertEqual(document["type"], record["type"])
            self.assertEqual(document["difficulty"], record["difficulty"])
            if number in (1, 2):
                self.assertEqual([row["key"] for row in document["options"]],
                                 ["A", "B", "C", "D"])
                self.assertEqual(document["answer"]["kind"], "choice")
            if number == 1:
                self.assertEqual(document["answer"]["final"], "A")
                self.assertEqual(document["extensions"]["org.jiuzhang.editor"]
                                 ["module_code"], "set_logic")
            if number == 2:
                self.assertEqual(document["answer"]["final"], "AC")
            if number == 3:
                self.assertEqual(document["answer"]["final"], "3")
            if number == 4:
                self.assertEqual(document["answer"]["final"],
                                 "(1)1；(2)证明见解析")
                self.assertTrue(str(document.get("solution") or "").strip())

    async def test_03_knowledge_step_trims_candidates_before_sending(self) -> None:
        many = [{"id": "kp_%02d" % index, "code": "kp_%02d" % index,
                 "name": "知识点%02d" % index, "module_codes": ["set_logic"]}
                for index in range(40)]
        catalog = dict(CATALOG, knowledge_points=many)
        records = _records_4()
        seen: dict[str, Any] = {}

        async def fake_call(binding, system, user, spot, semaphore):
            if spot.startswith("知识点"):
                payload = json.loads(user.split("\n", 1)[1])
                seen["payload"] = payload
                seen["knowledge_system"] = system
                return _knowledge_result(payload)
            wanted = _parse_numbers(user)
            return _extraction_result({n: records[n] for n in wanted})

        with mock.patch.object(ai_backfill, "_resolve_binding", return_value=_binding()), \
                mock.patch.object(ai_backfill, "_call_model", side_effect=fake_call):
            result = await ai_backfill.extract(
                MARKDOWN, expected_numbers=[1, 2, 3, 4],
                local_kinds={1: "single_choice", 2: "multiple_choice",
                             3: "fill_blank", 4: "solution"},
                catalog=catalog)
        self.assertEqual(len(result["records"]), 4)
        payload_items = seen["payload"]["questions"]
        self.assertEqual(len(payload_items), 4)
        for item in payload_items:
            candidates = item["knowledge_candidates"]
            self.assertTrue(1 <= len(candidates) <= 12, len(candidates))
            self.assertLess(len(candidates), len(many),
                            "知识点提示词只发裁剪候选，不塞全量词表")
        self.assertNotIn("kp_00", seen["knowledge_system"])
        self.assertIn("knowledge_candidates", seen["knowledge_system"])

    def test_02_validator_rejects_bad_fields_and_numbers(self) -> None:
        good = dict(_records_4()[1])
        normalized, problems, _warnings = ai_backfill.validate_record(
            good, 1, "single_choice", catalog=CATALOG)
        self.assertEqual(problems, [])
        self.assertEqual(normalized["difficulty"], "L2")
        self.assertEqual(normalized["module_code"], "set_logic")

        bad = dict(good, stem="考生注意：本试卷满分 150 分", options=[{"key": "A", "content": "1"}],
                   answer_keys=["E"], answer="E", type="banana")
        _normalized, problems, _warnings = ai_backfill.validate_record(
            bad, 1, None, catalog=CATALOG)
        self.assertTrue(problems)
        _normalized, problems, _warnings = ai_backfill.validate_record(
            good, 2, "single_choice", catalog=CATALOG)
        self.assertTrue(any("question_no" in item for item in problems))
        bad_options = dict(good, options=[{"key": "A", "content": "1"}],
                           answer="A", answer_keys=["A"])
        _normalized, problems, _warnings = ai_backfill.validate_record(
            bad_options, 1, "single_choice", catalog=CATALOG)
        self.assertTrue(any("选项数量" in item for item in problems))
        bad_answer = dict(good, answer="E", answer_keys=["E"])
        _normalized, problems, _warnings = ai_backfill.validate_record(
            bad_answer, 1, "single_choice", catalog=CATALOG)
        self.assertTrue(any("不在选项" in item for item in problems))

        module_bad = dict(good, module_code="not-a-module", difficulty="L9")
        normalized, problems, warnings = ai_backfill.validate_record(
            module_bad, 1, "single_choice", catalog=CATALOG)
        self.assertEqual(problems, [])
        self.assertEqual(normalized["module_code"], "")
        self.assertEqual(normalized["difficulty"], "L3")
        self.assertTrue(any("难度" in note for note in warnings))
        self.assertTrue(any("模块" in note for note in warnings))


class ChunkingAndRetryTest(unittest.IsolatedAsyncioTestCase):
    @staticmethod
    def _long_markdown(count: int = 19) -> tuple[str, dict[int, dict]]:
        paper = ["# 长卷测试中学 2024-2025 学年度期末", "", "# 数学", "",
                 "考生注意：", "", "1.本试卷满分 150 分.", "",
                 "## 一、选择题：本题共%d小题" % count, ""]
        answer = ["# 长卷测试中学 2024-2025 学年度期末", "", "# 数学", "",
                  "考生注意：", "", "1.本试卷满分 150 分.", "",
                  "## 一、选择题：本题共%d小题" % count, ""]
        records: dict[int, dict] = {}
        for number in range(1, count + 1):
            stem = "第 %d 题 已知 $x+%d=%d$，则 $x=$ （ ）" % (
                number, number, number + 1)
            opts = [{"key": key, "content": str(value)}
                    for key, value in zip("ABCD", (0, 1, 2, 3))]
            paper.append("%d. %sA.0 B.1 C.2 D.3" % (number, stem))
            paper.append("")
            answer.append("%d. %sA.0 B.1 C.2 D.3" % (number, stem))
            answer.append("")
            answer.append("【答案】A")
            answer.append("")
            answer.append("【解析】第 %d 题解析." % number)
            answer.append("")
            records[number] = {
                "question_no": number, "type": "single_choice", "stem": stem,
                "options": opts, "answer": "A", "answer_keys": ["A"],
                "solution": "第 %d 题解析." % number,
                "difficulty": "L2", "module_code": "set_logic"}
        return "\n".join(paper + answer), records

    async def test_01_long_paper_is_chunked_by_eight_and_merged(self) -> None:
        markdown, records = self._long_markdown(19)
        calls: list[tuple[str, list[int]]] = []

        async def fake_call(binding, system, user, spot, semaphore):
            wanted = _parse_numbers(user)
            calls.append((spot, wanted))
            return _extraction_result({n: records[n] for n in wanted})

        route: dict = {}
        catalog = dict(CATALOG, knowledge_points=[])
        with mock.patch.object(ai_backfill, "_resolve_binding", return_value=_binding()), \
                mock.patch.object(ai_backfill, "_call_model", side_effect=fake_call):
            result = await ai_backfill.extract(
                markdown, expected_numbers=list(range(1, 20)), route=route,
                label="B-LONG", catalog=catalog)
        self.assertEqual(sorted(result["records"]), list(range(1, 20)))
        self.assertEqual([spot for spot, _numbers in calls],
                         ["第 1-8 题", "第 9-16 题", "第 17-19 题"])
        self.assertEqual([numbers for _spot, numbers in calls],
                         [list(range(1, 9)), list(range(9, 17)),
                          [17, 18, 19]])
        self.assertEqual(result["chunks"], 3)
        self.assertEqual(result["calls"], 3)
        self.assertEqual(result["usage"]["prompt_tokens"], 3000)
        self.assertEqual(route["stats"]["ai_usage"]["calls"], 3)

    async def test_02_truncated_chunk_splits_and_retries(self) -> None:
        records = _records_4()
        calls: list[str] = []

        async def fake_call(binding, system, user, spot, semaphore):
            calls.append(spot)
            if spot == "第 1-4 题":
                return _extraction_result({}, "", finish="length",
                                          prompt=900, completion=10)
            wanted = _parse_numbers(user)
            return _extraction_result({n: records[n] for n in wanted})

        catalog = dict(CATALOG, knowledge_points=[])
        with mock.patch.object(ai_backfill, "_resolve_binding", return_value=_binding()), \
                mock.patch.object(ai_backfill, "_call_model", side_effect=fake_call):
            result = await ai_backfill.extract(
                MARKDOWN, expected_numbers=[1, 2, 3, 4], catalog=catalog)
        self.assertEqual(sorted(result["records"]), [1, 2, 3, 4])
        self.assertEqual(calls[0], "第 1-4 题")
        self.assertEqual(sorted(calls[1:]), ["第 1-2 题", "第 3-4 题"])
        self.assertEqual(result["calls"], 3)
        self.assertEqual(result["usage"]["calls"], 3)
        self.assertEqual(result["usage"]["completion_tokens"], 4010)

    async def test_03_bad_json_retries_same_chunk_once(self) -> None:
        records = _records_4()
        attempts = {"count": 0}

        async def fake_call(binding, system, user, spot, semaphore):
            attempts["count"] += 1
            if attempts["count"] == 1:
                return _extraction_result({}, "这不是 JSON")
            wanted = _parse_numbers(user)
            return _extraction_result({n: records[n] for n in wanted})

        catalog = dict(CATALOG, knowledge_points=[])
        with mock.patch.object(ai_backfill, "_resolve_binding", return_value=_binding()), \
                mock.patch.object(ai_backfill, "_call_model", side_effect=fake_call):
            result = await ai_backfill.extract(
                MARKDOWN, expected_numbers=[1, 2, 3, 4], catalog=catalog)
        self.assertEqual(sorted(result["records"]), [1, 2, 3, 4])
        self.assertEqual(result["calls"], 2)

    async def test_04_overlong_snippet_splits_before_calling(self) -> None:
        records = _records_4()
        long_stem = "已知 " + ("很长的题干文字" * 400) + "，则 $x=$ （ ）"
        markdown = MARKDOWN.replace("已知 $x+1=2$，则 $x=$ （ ）", long_stem)
        records[1] = dict(records[1], stem=long_stem)
        calls: list[list[int]] = []

        async def fake_call(binding, system, user, spot, semaphore):
            wanted = _parse_numbers(user)
            calls.append(wanted)
            return _extraction_result({n: records[n] for n in wanted})

        catalog = dict(CATALOG, knowledge_points=[])
        with mock.patch.dict("os.environ", {"JZO_WHOLE_AI_CHUNK_CHARS": "4000"}), \
                mock.patch.object(ai_backfill, "_resolve_binding", return_value=_binding()), \
                mock.patch.object(ai_backfill, "_call_model", side_effect=fake_call):
            result = await ai_backfill.extract(
                markdown, expected_numbers=[1, 2, 3, 4], catalog=catalog)
        self.assertEqual(sorted(result["records"]), [1, 2, 3, 4])
        self.assertGreaterEqual(len(calls), 2)
        self.assertTrue(all(len(numbers) < 4 for numbers in calls),
                        "超长片段必须在调用前先按题号拆小")


class WholeFallbackTest(unittest.IsolatedAsyncioTestCase):
    def _items(self, count: int = 2) -> list[dict]:
        return [{"id": "p%d" % number, "page_no": 1,
                 "question": {"stem": "旧题干", "source": {"question_no": str(number)}}}
                for number in range(1, count + 1)]

    async def test_01_validation_failure_is_recorded_without_local_fallback(self) -> None:
        markdown = (
            "## 一、选择题\n\n"
            "1. AI题干一 已知 $x=1$ （ ）A.1 B.2 C.3 D.4\n\n"
            "2. 本地题干二 已知 $y=2$ （ ）A.1 B.2 C.3 D.4\n"
        )
        saved: dict[int, dict] = {}
        route: dict = {}

        def save(_item, document, _batch_id, _origin, _failure=None, **_kwargs):
            number = int((document.get("source") or {}).get("question_no") or 0)
            saved[number] = document
            return True

        async def fake_call(binding, system, user, spot, semaphore):
            rows = [
                {"question_no": 1, "type": "single_choice",
                 "stem": "AI题干一 已知 $x=1$ （ ）",
                 "options": [{"key": "A", "content": "1"},
                             {"key": "B", "content": "2"},
                             {"key": "C", "content": "3"},
                             {"key": "D", "content": "4"}],
                 "answer": "A", "answer_keys": ["A"], "solution": "",
                 "difficulty": "L2", "module_code": "set_logic"},
                {"question_no": 2, "type": "single_choice",
                 "stem": "考生注意：本地题干二 已知 $y=2$ （ ）",
                 "options": [{"key": "A", "content": "1"},
                             {"key": "B", "content": "2"}],
                 "answer": "B", "answer_keys": ["B"], "solution": "",
                 "difficulty": "L2", "module_code": "set_logic"},
            ]
            wanted = _parse_numbers(user) or [1, 2]
            return _extraction_result({row["question_no"]: row
                                       for row in rows if row["question_no"] in wanted})

        binding = SimpleNamespace(base_url="https://mineru.test", api_key="k",
                                  model="mineru")
        with mock.patch.object(mineru_extract, "extract_batch",
                               return_value=[{"ok": True, "markdown": markdown}]), \
                mock.patch.object(ai_backfill, "mode", return_value="ai"), \
                mock.patch.object(ai_backfill, "catalog_data",
                                  return_value=dict(CATALOG, knowledge_points=[])), \
                mock.patch.object(ai_backfill, "_resolve_binding",
                                  return_value=_binding()), \
                mock.patch.object(ai_backfill, "_call_model", side_effect=fake_call), \
                mock.patch.object(recognize_shared, "save_back", side_effect=save), \
                mock.patch.object(mineru_whole, "region_anchors", return_value={}):
            result = await mineru_whole._run_whole(
                "B-AI", self._items(), [0, 1], binding, route, None,
                {"ok": True, "name": "原卷.pdf", "data": b"%PDF", "pages": 1})
        self.assertTrue(result["ok"])
        self.assertEqual(result["filled"], 1, "AI 拒收的题不再用旧本地规则兜底")
        self.assertIn("题干一", saved[1]["stem"])
        self.assertNotIn(2, saved)
        self.assertEqual(saved[1]["type"], "single_choice")
        self.assertEqual(
            (saved[1].get("extensions") or {}).get("org.jiuzhang.editor", {})
            .get("module_code"), "set_logic")
        rejected = [entry for entry in route["failures"]
                    if entry.get("code") == "whole_ai_rejected"]
        self.assertEqual([entry["question_no"] for entry in rejected], [2])
        self.assertEqual(rejected[0]["severity"], "warn")
        self.assertIn("2", route["ai_backfill"]["rejected"])
        self.assertEqual(route["persisted_questions"], 1)
        self.assertEqual(route["missing_question_nos"], [2])
        self.assertEqual(route["stats"]["ai_usage"]["calls"], 1)
        self.assertEqual(route["stats"]["ai_backfill"]["mode"], "ai")

    async def test_02_whole_ai_failure_records_failure_without_local_fallback(self) -> None:
        markdown = (
            "## 一、选择题\n\n"
            "1. 本地题干一 已知 $x=1$ （ ）A.1 B.2 C.3 D.4\n\n"
            "2. 本地题干二 已知 $y=2$ （ ）A.1 B.2 C.3 D.4\n"
        )
        saved: dict[int, dict] = {}
        route: dict = {}

        def save(_item, document, _batch_id, _origin, _failure=None, **_kwargs):
            number = int((document.get("source") or {}).get("question_no") or 0)
            saved[number] = document
            return True

        async def fake_call(_binding, _system, _user, _spot, _semaphore):
            raise RuntimeError("upstream timeout")

        binding = SimpleNamespace(base_url="https://mineru.test", api_key="k",
                                  model="mineru")
        with mock.patch.object(mineru_extract, "extract_batch",
                               return_value=[{"ok": True, "markdown": markdown}]), \
                mock.patch.object(ai_backfill, "mode", return_value="ai"), \
                mock.patch.object(ai_backfill, "catalog_data",
                                  return_value=dict(CATALOG, knowledge_points=[])), \
                mock.patch.object(ai_backfill, "_resolve_binding",
                                  return_value=_binding()), \
                mock.patch.object(ai_backfill, "_call_model", side_effect=fake_call), \
                mock.patch.object(recognize_shared, "save_back", side_effect=save), \
                mock.patch.object(mineru_whole, "region_anchors", return_value={}):
            result = await mineru_whole._run_whole(
                "B-AI2", self._items(), [0, 1], binding, route, None,
                {"ok": True, "name": "原卷.pdf", "data": b"%PDF", "pages": 1})
        self.assertFalse(result["ok"])
        self.assertEqual(result["filled"], 0)
        self.assertEqual(saved, {})
        failed = [entry for entry in route["failures"]
                  if entry.get("code") == "whole_ai_failed"]
        self.assertEqual(len(failed), 1)
        self.assertEqual(failed[0]["severity"], "warn")
        self.assertIn("upstream timeout", failed[0]["reason"])

    async def test_03_shadow_mode_observes_ai_but_writes_local(self) -> None:
        markdown = "## 一、选择题\n\n1. 本地题干一 已知 $x=1$ （ ）A.1 B.2 C.3 D.4\n"
        saved: dict[int, dict] = {}
        route: dict = {}

        def save(_item, document, _batch_id, _origin, _failure=None, **_kwargs):
            saved[1] = document
            return True

        async def fake_call(_binding, _system, user, _spot, _semaphore):
            row = {"question_no": 1, "type": "single_choice",
                   "stem": "本地题干一 已知 $x=1$ （ ）",
                   "options": [{"key": "A", "content": "1"},
                               {"key": "B", "content": "2"},
                               {"key": "C", "content": "3"},
                               {"key": "D", "content": "4"}],
                   "answer": "A", "answer_keys": ["A"], "solution": "",
                   "difficulty": "L2", "module_code": "set_logic"}
            wanted = _parse_numbers(user) or [1]
            return _extraction_result({1: row} if 1 in wanted else {})

        binding = SimpleNamespace(base_url="https://mineru.test", api_key="k",
                                  model="mineru")
        with mock.patch.object(mineru_extract, "extract_batch",
                               return_value=[{"ok": True, "markdown": markdown}]), \
                mock.patch.object(ai_backfill, "mode", return_value="shadow"), \
                mock.patch.object(ai_backfill, "catalog_data",
                                  return_value=dict(CATALOG, knowledge_points=[])), \
                mock.patch.object(ai_backfill, "_resolve_binding",
                                  return_value=_binding()), \
                mock.patch.object(ai_backfill, "_call_model", side_effect=fake_call), \
                mock.patch.object(recognize_shared, "save_back", side_effect=save), \
                mock.patch.object(mineru_whole, "region_anchors", return_value={}):
            result = await mineru_whole._run_whole(
                "B-AI3", self._items(1), [0], binding, route, None,
                {"ok": True, "name": "原卷.pdf", "data": b"%PDF", "pages": 1})
        self.assertTrue(result["ok"])
        self.assertIn("本地题干一", saved[1]["stem"])
        self.assertEqual(route["ai_backfill_shadow"]["accepted"], [1])
        self.assertEqual(route["stats"]["ai_usage"]["calls"], 1)


class AnswerAreaNormalizeTest(unittest.TestCase):
    def test_compact_b106_answer_area_is_normalized_to_all_22_questions(self) -> None:
        from app.core.ingest.recognize import ai_backfill_chunk

        markdown = (
            "## 一、单选题\n\n1. 已知 $x=1$，则 $x=$ （ ）A.1 B.2 C.3 D.4\n\n"
            "## 二、多选题\n\n9. 下列说法正确的是（ ）A.甲 B.乙 C.丙 D.丁\n\n"
            "## 三、填空题\n\n13. 若 $x=1$，则 $x=$ \\_\\_\\_.\n\n"
            "## 四、解答题\n\n17. 已知 $f(x)=x$，（1）求 $f(1)$.\n\n"
            "# 某校 2022—2023 学年度期末考试 数学 答案\n\n"
            "## 一、单选题\n\n1——8 CADCCBAB\n\n"
            "## 二、多选题\n\n9.ABD 10.BCD 11.AC 12.ABD\n\n"
            "## 三、填空题\n\n"
            "13. $\\frac { 5 } { 2 }$ 14.3 15. $\\frac { 7 } { 1 6 }$ 16. $\\frac { \\sqrt { 5 } } { 3 }$\n\n"
            "## 四、解答题\n\n"
            "17.（Ⅰ） $A = \\frac { \\pi } { 3 }$ （Ⅱ）2， 2\n\n"
            "18. （Ⅰ）略\n\n"
            "19.（Ⅰ）0.035 ； 38.5 ; 47 （Ⅱ） $\\frac { 2 } { 5 }$\n\n"
            "20.（Ⅰ）略 （Ⅱ）靠近 B 的三等分点21. （Ⅰ） $\\frac { \\pi } { 4 }$\n\n"
            "22.（Ⅰ）略 （Ⅱ） $\\frac { \\sqrt { 6 } } { 3 }$ （Ⅲ） $\\frac { \\pi } { 2 }$"
        )
        normalized, info = ai_backfill_chunk.normalize_markdown(markdown)
        self.assertTrue(info["changed"])
        paper, answer = ai_backfill_chunk.split_paper_answer(normalized)
        positions = ai_backfill_chunk.question_positions(answer, allow_bare=True)
        self.assertEqual(sorted(positions), list(range(1, 23)))
        joined = "\n".join(answer)
        self.assertIn("14. 3", joined)
        self.assertIn("1. C", joined)
        self.assertIn("9.ABD", joined)
        self.assertIn("20.（Ⅰ）略", joined)
        self.assertIn("21. （Ⅰ）", joined)
        # 试卷版片段不能被答案区归一误改
        self.assertIn("1. 已知 $x=1$", "\n".join(paper))

    def test_html_answer_table_is_expanded(self) -> None:
        from app.core.ingest.answer_lines import normalize_answer_lines

        lines = normalize_answer_lines(
            "## 一、选择题\n"
            "<table><tr><td>1</td><td>2</td><td>11</td></tr>"
            "<tr><td>C</td><td>D</td><td>ACD</td></tr></table>\n")
        self.assertIn("1. C", lines)
        self.assertIn("2. D", lines)
        self.assertIn("11. ACD", lines)

    def test_chunk_snippet_appends_short_answer_area_when_no_heads(self) -> None:
        from app.core.ingest.recognize import ai_backfill_chunk

        snippet = ai_backfill_chunk.chunk_snippet(
            ["## 一、选择题\n1. 题干"], ["答案：A（速查）"], [1])
        self.assertIn("【答案解析版片段】", snippet)
        self.assertIn("答案：A（速查）", snippet)

    def test_solutions_parse_compact_range_and_glued_143(self) -> None:
        from app.core.ingest.intake import solutions

        range_entries = solutions.parse("1——8 CADCCBAB", detailed=False)
        self.assertEqual("".join(range_entries[n].answer for n in range(1, 9)),
                         "CADCCBAB")
        fill = solutions.parse(
            "13. $\\frac{5}{2}$ 14.3 15. $\\frac{7}{16}$ 16. $\\frac{\\sqrt5}{3}$",
            detailed=False)
        self.assertEqual(sorted(fill), [13, 14, 15, 16])
        self.assertEqual(fill[14].answer, "3")
        self.assertEqual(fill[13].answer, "$\\frac{5}{2}$")


class AnswerCoverageTest(unittest.IsolatedAsyncioTestCase):
    async def test_empty_ai_answer_with_source_answers_warns_and_counts(self) -> None:
        markdown = (
            "## 一、选择题\n\n"
            "1. 已知 $x+1=2$，则 $x=$ （ ）A.1 B.2 C.3 D.4\n\n"
            "# 参考答案\n\n1. A\n"
        )
        row = {"question_no": 1, "type": "single_choice",
               "stem": "已知 $x+1=2$，则 $x=$ （ ）",
               "options": [{"key": "A", "content": "1"},
                           {"key": "B", "content": "2"},
                           {"key": "C", "content": "3"},
                           {"key": "D", "content": "4"}],
               "answer": "", "answer_keys": [], "solution": "",
               "difficulty": "L2", "module_code": "set_logic"}

        async def fake_call(binding, system, user, spot, semaphore):
            wanted = _parse_numbers(user) or [1]
            return _extraction_result({1: row} if 1 in wanted else {})

        route: dict = {}
        with mock.patch.object(ai_backfill, "_resolve_binding", return_value=_binding()), \
                mock.patch.object(ai_backfill, "_call_model", side_effect=fake_call), \
                mock.patch.object(ai_backfill, "catalog_data",
                                  return_value=dict(CATALOG, knowledge_points=[])):
            result = await ai_backfill.extract(
                markdown, expected_numbers=[1], local_kinds={1: "single_choice"},
                route=route, label="B-EMPTY", catalog=dict(CATALOG, knowledge_points=[]))
        coverage = result["answer_coverage"]
        self.assertTrue(coverage["source_answer_area"])
        self.assertEqual(coverage["with_answer"], 0)
        self.assertEqual(coverage["empty_answer"], [1])
        self.assertTrue(any("源文有答案区" in note for note in result["warnings"]))
        self.assertEqual(route["stats"]["ai_backfill"]["answer_coverage"], coverage)


class WholeAnswerMergeTest(unittest.IsolatedAsyncioTestCase):
    async def test_empty_ai_answer_merges_local_source_answer_and_marks_original(self) -> None:
        markdown = (
            "## 一、选择题\n\n"
            "1. 已知 $x+1=2$，则 $x=$ （ ）A.1 B.2 C.3 D.4\n\n"
            "# 参考答案\n\n1——1 A\n"
        )
        saved: dict[int, dict] = {}
        route: dict = {}

        def save(_item, document, _batch_id, _origin, _failure=None, **_kwargs):
            number = int((document.get("source") or {}).get("question_no") or 0)
            saved[number] = document
            return True

        async def fake_call(binding, system, user, spot, semaphore):
            if spot.startswith("知识点"):
                payload = json.loads(user.split("\n", 1)[1])
                return _knowledge_result(payload)
            row = {"question_no": 1, "type": "single_choice",
                   "stem": "已知 $x+1=2$，则 $x=$ （ ）",
                   "options": [{"key": "A", "content": "1"},
                               {"key": "B", "content": "2"},
                               {"key": "C", "content": "3"},
                               {"key": "D", "content": "4"}],
                   "answer": "", "answer_keys": [], "solution": "",
                   "difficulty": "L2", "module_code": "set_logic"}
            return _extraction_result({1: row})

        binding = SimpleNamespace(base_url="https://mineru.test", api_key="k",
                                  model="mineru")
        with mock.patch.object(mineru_extract, "extract_batch",
                               return_value=[{"ok": True, "markdown": markdown}]), \
                mock.patch.object(ai_backfill, "mode", return_value="ai"), \
                mock.patch.object(ai_backfill, "catalog_data",
                                  return_value=dict(CATALOG, knowledge_points=[])), \
                mock.patch.object(ai_backfill, "_resolve_binding",
                                  return_value=_binding()), \
                mock.patch.object(ai_backfill, "_call_model", side_effect=fake_call), \
                mock.patch.object(recognize_shared, "save_back", side_effect=save), \
                mock.patch.object(mineru_whole, "region_anchors", return_value={}):
            result = await mineru_whole._run_whole(
                "B-MERGE", self._items(1), [0], binding, route, None,
                {"ok": True, "name": "原卷.pdf", "data": b"%PDF", "pages": 1})
        self.assertTrue(result["ok"])
        self.assertEqual(saved[1]["answer"]["final"], "A")
        own = (saved[1].get("extensions") or {}).get("org.jiuzhang.editor") or {}
        self.assertEqual(own.get("answer_from"), "original")
        self.assertEqual(route["ai_backfill"]["answer_coverage"]
                         ["persisted_with_answer"], 1)

    def _items(self, count: int = 1) -> list[dict]:
        return [{"id": "p%d" % number, "page_no": 1,
                 "question": {"stem": "旧题干", "source": {"question_no": str(number)}}}
                for number in range(1, count + 1)]


if __name__ == "__main__":
    unittest.main()
