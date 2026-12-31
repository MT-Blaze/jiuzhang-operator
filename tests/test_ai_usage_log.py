"""AI 用量进【运行日志】：一行文本的形状、缓存口径、失败脸，以及两条送达通道。

口径（2026-12-04）：
- 真实 token 只从 provider 回包 ``usage`` 取；DeepSeek 认 ``prompt_cache_hit_tokens`` /
  ``prompt_cache_miss_tokens``，OpenAI 兼容认 ``prompt_tokens_details.cached_tokens``；
- 没有缓存字段就写「缓存 —」，绝不拿 0 冒充命中；
- 失败 / 超时 / 截断同样留一条，写明原因与已消耗的 token（拿不到就 —）；
- 送达只有两条：前台单题走响应 ``ai_log`` → 宿主 replyHost → 底栏；
  批量识别走批次 progress 流水（既有 5 秒轮询）→ 底栏。

运行：``.venv/Scripts/python.exe -m unittest tests.test_ai_usage_log``
"""

from __future__ import annotations

import asyncio
import io
import unittest
import urllib.error
from unittest import mock

try:  # 录题后端已迁入插件：把模块名挂回历史路径供断言复用
    from tests import editor_v2_support  # noqa: F401
except ModuleNotFoundError:  # 直接按脚本路径运行时补一次仓库根
    import sys as _sys
    import pathlib as _path

    _sys.path.insert(0, str(_path.Path(__file__).resolve().parents[1]))
    from tests import editor_v2_support  # noqa: F401

from fastapi import HTTPException

from app.api import ai_center as ai_center_api
from app.api import meta as meta_api
from app.core.ai.platform import center as ai_center
from app.core.ai.platform import client as ai_client
from app.core.ai.platform import usage as ai_usage
from tests.core_sources import stage_source

DEEPSEEK_USAGE = {
    "prompt_tokens": 1240,
    "completion_tokens": 386,
    "prompt_cache_hit_tokens": 1024,
    "prompt_cache_miss_tokens": 216,
}


def _response(payload: dict) -> object:
    """假 Response：provider 只读 body 与上下文管理器协议。"""

    class FakeResponse:
        status = 200

        def read(self) -> bytes:
            from app.core import wire

            return wire.dumps(payload).encode("utf-8")

        def __enter__(self):
            return self

        def __exit__(self, *_exc) -> bool:
            return False

    return FakeResponse()


class LineFormatTest(unittest.TestCase):
    """一行的形状就是老师看到的那一行，次序与单位不许漂。"""

    def test_01_deepseek_cache_hit_and_miss_are_real_numbers(self) -> None:
        line = ai_usage.format_line(
            "solve", "DeepSeek-V4.1-Flash", DEEPSEEK_USAGE,
            elapsed_ms=3900, max_tokens=8000, finish_reason="stop")
        self.assertEqual(
            line,
            "[AI] 解题 · DeepSeek-V4.1-Flash · 输入 1240（缓存命中 1024 / 未命中 216）"
            " · 输出 386 · 3.9s · 8000/stop")

    def test_02_provider_without_cache_fields_says_dash(self) -> None:
        """该 provider 不返回缓存统计：写「缓存 —」，不许编 0 命中。"""
        line = ai_usage.format_line(
            "ocr", "qwen-vl-max", {"prompt_tokens": 1240, "completion_tokens": 386},
            elapsed_ms=3900, max_tokens=4000, finish_reason="stop")
        self.assertIn("输入 1240（缓存 —）", line)
        self.assertNotIn("缓存命中 0", line)

    def test_03_openai_nested_cached_tokens_are_understood(self) -> None:
        hit, miss = ai_usage.cache_tokens(
            {"prompt_tokens": 100, "prompt_tokens_details": {"cached_tokens": 40}})
        self.assertEqual((hit, miss), (40, 60))

    def test_04_unknown_usage_is_all_dashes_not_zeros(self) -> None:
        line = ai_usage.format_line("meta", "m", None, elapsed_ms=90, max_tokens=200)
        self.assertIn("输入 —（缓存 —）", line)
        self.assertIn("输出 —", line)
        self.assertIn("200/—", line)

    def test_05_truncation_is_spelled_out(self) -> None:
        for reason in ("length", "max_tokens", "truncated"):
            line = ai_usage.format_line("solve", "m", DEEPSEEK_USAGE, max_tokens=8000,
                                        finish_reason=reason)
            self.assertTrue(line.endswith("8000/truncated"), line)

    def test_06_failure_keeps_reason_and_any_consumed_tokens(self) -> None:
        line = ai_usage.format_line(
            "solve", "m", DEEPSEEK_USAGE, elapsed_ms=1200, max_tokens=8000,
            finish_reason="", error="AI API error 500: boom")
        self.assertIn("输出 386", line)
        self.assertIn("8000/—", line)
        self.assertTrue(line.endswith("失败：AI API error 500: boom"), line)

    def test_07_mock_is_marked_and_invents_no_tokens(self) -> None:
        line = ai_usage.format_line("solve", "mock-agent-v1", None, max_tokens=8000,
                                    mock=True)
        self.assertIn("输入 —（缓存 —）", line)
        self.assertIn("输出 —", line)
        self.assertTrue(line.endswith("Mock 未真实调用"), line)

    def test_08_all_five_task_slots_have_chinese_labels(self) -> None:
        # 解析链路的三种调用（layout / ocr / answer_page）也必须有中文标签，
        # 且彼此不同——否则日志里三种调用又糊成同一行（P2）。
        for task in ("ocr", "layout", "answer_page", "solve", "meta", "tikz", "mineru"):
            self.assertIn(task, ai_usage.TASK_LABELS)
            self.assertNotEqual(ai_usage.TASK_LABELS[task], task)
        self.assertEqual(ai_usage.TASK_LABELS["solve"], "解题")
        self.assertEqual(len({ai_usage.TASK_LABELS[key]
                              for key in ("ocr", "layout", "answer_page")}), 3)


class ProviderRecordTest(unittest.TestCase):
    """记账点在 provider 里：真实时长、真实 usage，失败也记一条。"""

    def _provider(self):
        return ai_client.OpenAICompatibleProvider(
            api_key="fixture-key", base_url="https://gateway.test/v1",
            default_model="DeepSeek-V4.1-Flash")

    def test_01_success_line_carries_usage_cache_and_finish_reason(self) -> None:
        payload = {
            "model": "DeepSeek-V4.1-Flash",
            "choices": [{"message": {"content": "x"}, "finish_reason": "stop"}],
            "usage": DEEPSEEK_USAGE,
        }
        with ai_usage.collect() as lines:
            with mock.patch.object(ai_client.urllib.request, "urlopen",
                                   side_effect=lambda *_a, **_k: _response(payload)):
                result = asyncio.run(self._provider().chat_completion(
                    "s", "u", max_tokens=8000, task="solve"))
        self.assertEqual(result["cache"], {"hit_tokens": 1024, "miss_tokens": 216})
        self.assertEqual(result["usage"]["prompt_tokens"], 1240)
        self.assertEqual(len(lines), 1)
        self.assertIn("[AI] 解题 · DeepSeek-V4.1-Flash", lines[0])
        self.assertIn("输入 1240（缓存命中 1024 / 未命中 216）", lines[0])
        self.assertIn("输出 386", lines[0])
        # 三个座位可能同名：一行末尾必须带「账号 @ 端点」，否则分不清是谁掏的钱。
        self.assertTrue(
            lines[0].endswith("8000/stop · openai-compatible @ gateway.test"), lines[0])

    def test_02_http_error_is_logged_then_raised(self) -> None:
        def boom(*_a, **_k):
            raise urllib.error.HTTPError(
                "https://gateway.test/v1/chat/completions", 500,
                "Server Error", None, io.BytesIO(b'{"error":"boom"}'))

        with ai_usage.collect() as lines:
            with mock.patch.object(ai_client.urllib.request, "urlopen", side_effect=boom):
                with self.assertRaises(RuntimeError):
                    asyncio.run(self._provider().chat_completion(
                        "s", "u", max_tokens=200, task="meta"))
        self.assertEqual(len(lines), 1)
        self.assertIn("[AI] 元数据", lines[0])
        self.assertIn("500", lines[0])
        self.assertIn("失败：", lines[0])

    def test_03_timeout_is_logged_then_raised(self) -> None:
        with ai_usage.collect() as lines:
            with mock.patch.object(ai_client.urllib.request, "urlopen",
                                   side_effect=TimeoutError("timed out")):
                with self.assertRaises(TimeoutError):
                    asyncio.run(self._provider().chat_completion(
                        "s", "u", max_tokens=4000, task="ocr"))
        self.assertEqual(len(lines), 1)
        self.assertIn("失败：模型调用失败", lines[0])

    def test_04_mock_mode_logs_without_inventing_tokens(self) -> None:
        provider = ai_client.OpenAICompatibleProvider()  # 无 Key = Mock
        with ai_usage.collect() as lines:
            asyncio.run(provider.chat_completion("s", "u", max_tokens=800, task="refine"))
        self.assertEqual(len(lines), 1)
        self.assertIn("Mock 未真实调用", lines[0])

    def test_05_batch_sink_wins_over_collector(self) -> None:
        """批量作业挂的是批次流水：同一行不能再被请求收集器拿走，否则面板会重。"""
        payload = {"model": "m", "choices": [{"message": {"content": "x"},
                                             "finish_reason": "stop"}],
                   "usage": DEEPSEEK_USAGE}
        seen: list[str] = []
        ai_usage.bind_sink(seen.append)
        try:
            with ai_usage.collect() as lines:
                with mock.patch.object(ai_client.urllib.request, "urlopen",
                                       side_effect=lambda *_a, **_k: _response(payload)):
                    asyncio.run(self._provider().chat_completion("s", "u", task="ocr"))
        finally:
            ai_usage.clear_sink()
        self.assertEqual(len(seen), 1)
        self.assertEqual(lines, [])
        # P2：逐题识别改叫「单题识别」（版面探块/答案页各有自己的标签）。
        self.assertIn("[AI] 单题识别", seen[0])

    def test_06_account_and_endpoint_ride_every_line(self) -> None:
        """三个座位可能同名：日志末尾必须是「账号 @ 端点」，Mock 也一样。"""
        provider = ai_client.OpenAICompatibleProvider(
            api_key="fixture-key", base_url="https://api.deepseek.com/v1",
            default_model="deepseek-flash", label="DeepSeek")
        payload = {"model": "deepseek-flash",
                   "choices": [{"message": {"content": "x"}, "finish_reason": "stop"}],
                   "usage": DEEPSEEK_USAGE}
        with ai_usage.collect() as lines:
            with mock.patch.object(ai_client.urllib.request, "urlopen",
                                   side_effect=lambda *_a, **_k: _response(payload)):
                asyncio.run(provider.chat_completion("s", "u", max_tokens=8000, task="solve"))
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].endswith("DeepSeek @ api.deepseek.com"), lines[0])

        offline = ai_client.OpenAICompatibleProvider(label="DeepSeek")
        with ai_usage.collect() as lines:
            asyncio.run(offline.chat_completion("s", "u", task="solve"))
        self.assertIn("Mock 未真实调用", lines[0])
        self.assertTrue(lines[0].endswith("DeepSeek @ api.openai.com"), lines[0])

    def test_07_extra_note_is_appended_after_account(self) -> None:
        """回退等补充说明排在「账号 @ 端点」之后，账号信息永远不会被顶掉。"""
        payload = {"model": "m",
                   "choices": [{"message": {"content": "x"}, "finish_reason": "stop"}],
                   "usage": DEEPSEEK_USAGE}
        with ai_usage.collect() as lines:
            with mock.patch.object(ai_client.urllib.request, "urlopen",
                                   side_effect=lambda *_a, **_k: _response(payload)):
                asyncio.run(self._provider().chat_completion(
                    "s", "u", task="meta", note="旧注册表回退"))
        self.assertTrue(
            lines[0].endswith("openai-compatible @ gateway.test · 旧注册表回退"), lines[0])


class VolumeTallyTest(unittest.TestCase):
    """整卷 token 汇总：按套卷各开一份账，输入含缓存，Mock/MinerU 不计。"""

    def tearDown(self) -> None:
        ai_usage.clear_tally()
        ai_usage.clear_sink()

    def test_01_accumulates_input_output_and_cache(self) -> None:
        tally = ai_usage.begin_tally()
        ai_usage.record("ocr", "m", {
            "prompt_tokens": 100, "completion_tokens": 20,
            "prompt_cache_hit_tokens": 60, "prompt_cache_miss_tokens": 40,
        })
        ai_usage.record("answer_page", "m", {
            "prompt_tokens": 50, "completion_tokens": 10,
            "prompt_tokens_details": {"cached_tokens": 30},
        })
        # MinerU 按页计额度、Mock 未真实调用：两者都不进 token 账。
        ai_usage.record("mineru", "m", None)
        ai_usage.record("ocr", "mock", None, mock=True)
        snapshot = ai_usage.tally_snapshot(tally)
        self.assertEqual(snapshot["calls"], 2)
        self.assertEqual(snapshot["prompt_tokens"], 150)
        self.assertEqual(snapshot["completion_tokens"], 30)
        self.assertEqual(snapshot["total_tokens"], 180)
        self.assertEqual(snapshot["cache_hit_tokens"], 90)
        self.assertEqual(snapshot["cache_miss_tokens"], 60)
        self.assertEqual(snapshot["usage_unknown_calls"], 0)
        self.assertEqual(snapshot["cache_unknown_calls"], 0)

    def test_02_unknown_usage_stays_none_not_zero(self) -> None:
        tally = ai_usage.begin_tally()
        ai_usage.record("ocr", "m", None, error="AI API error 500: boom")
        snapshot = ai_usage.tally_snapshot(tally)
        self.assertEqual(snapshot["calls"], 1)
        self.assertIsNone(snapshot["prompt_tokens"])
        self.assertIsNone(snapshot["completion_tokens"])
        self.assertIsNone(snapshot["total_tokens"])
        self.assertEqual(snapshot["usage_unknown_calls"], 1)
        self.assertEqual(snapshot["cache_unknown_calls"], 1)

    def test_03_each_job_gets_its_own_tally(self) -> None:
        first = ai_usage.begin_tally()
        ai_usage.record("ocr", "m", {"prompt_tokens": 100, "completion_tokens": 20})
        second = ai_usage.begin_tally()
        ai_usage.record("ocr", "m", {"prompt_tokens": 50, "completion_tokens": 10})
        self.assertEqual(ai_usage.tally_snapshot(first)["total_tokens"], 120)
        self.assertEqual(ai_usage.tally_snapshot(second)["total_tokens"], 60)

    def test_04_no_calls_reports_zero_for_structured_stats(self) -> None:
        snapshot = ai_usage.tally_snapshot(ai_usage.begin_tally())
        self.assertEqual(snapshot["calls"], 0)
        self.assertEqual(snapshot["prompt_tokens"], 0)
        self.assertEqual(snapshot["completion_tokens"], 0)
        self.assertEqual(snapshot["total_tokens"], 0)


class RouteChannelTest(unittest.TestCase):
    """前台接口把行放进响应 ai_log，宿主 replyHost 才落得了底栏。"""

    def test_01_recognize_route_returns_ai_log(self) -> None:
        async def fake_recognize(images, context, task):
            ai_usage.record("ocr", "qwen-vl-max",
                            {"prompt_tokens": 10, "completion_tokens": 5},
                            max_tokens=4000, finish_reason="stop")
            return {"ok": True}

        body = ai_center_api.RecognizeRequest(images=[], context={}, task="ocr")
        with mock.patch.object(ai_center_api.ai_recognize, "recognize", fake_recognize):
            result = asyncio.run(ai_center_api.recognize(body))
        self.assertTrue(result["ok"])
        self.assertEqual(len(result["ai_log"]), 1)
        self.assertIn("[AI] 单题识别", result["ai_log"][0])

    def test_02_meta_failure_carries_ai_log_in_detail(self) -> None:
        async def fake_suggest(*_a, **_k):
            ai_usage.record("meta", "m", None, max_tokens=200,
                            error="AI API error 500: boom")
            raise meta_api.dictionary.MetaDictError("AI 补全失败：AI API error 500: boom")

        with mock.patch.object(meta_api.dictionary, "suggest_school_full_name",
                               fake_suggest):
            with self.assertRaises(HTTPException) as caught:
                asyncio.run(meta_api.meta_schools_suggest({"short_name": "哈三中"}))
        self.assertEqual(caught.exception.status_code, 502)
        self.assertEqual(caught.exception.detail["code"], "ai_call_failed")
        self.assertEqual(len(caught.exception.detail["ai_log"]), 1)
        self.assertIn("失败：", caught.exception.detail["ai_log"][0])


class MetaFallbackVisibilityTest(unittest.TestCase):
    """【元数据】座位没配时仍可回落旧注册表，但日志与返回值都要写明「旧注册表」。"""

    def test_01_fallback_note_reaches_result_and_log(self) -> None:
        dictionary = meta_api.dictionary
        empty = ai_center.TaskBinding("meta", "", "", "", "", "")
        seen: dict[str, str] = {}
        real_chat = ai_client.chat_completion

        async def fallback(system_prompt, user_message, **kwargs):
            seen.update(kwargs)
            return await real_chat(system_prompt, user_message, **kwargs)

        offline = ai_client.OpenAICompatibleProvider(label="fallback-test")
        with ai_usage.collect() as lines:
            with mock.patch.object(dictionary.ai_center, "resolve_task", return_value=empty), \
                 mock.patch.object(dictionary.ai_client, "chat_completion", fallback), \
                 mock.patch.object(ai_client, "get_client", return_value=offline):
                result = asyncio.run(dictionary.suggest_school_full_name("哈三中", ""))
        self.assertEqual(result["note"], "旧注册表回退（未配置【元数据】座位）")
        self.assertEqual(len(lines), 1)
        self.assertIn("旧注册表", lines[0])
        self.assertIn("fallback-test @ api.openai.com", lines[0])
        self.assertIn("旧注册表", seen.get("note", ""))


class CallSiteCoverageTest(unittest.TestCase):
    """每个 AI 调用点都要带上任务位标签，MinerU 两个路径都要落一条账。"""

    def _source(self, rel: str) -> str:
        from app.core.config import plugin_source_root

        root = plugin_source_root()
        assert root is not None, "开发树必须能解析插件源码根"
        return (root / "org.jiuzhang.editor" / "backend" / rel).read_text(encoding="utf-8")

    def test_01_every_chat_call_site_passes_a_task(self) -> None:
        # api/agents.py 已改为确定性规则清洗（不调模型），不再要求 task=。
        for rel in ("ai/recognition/recognize.py", "pending/meta/dictionary.py",
                    "ingest/intake/media.py", "ingest/layout/cloud.py"):
            self.assertIn("task=", self._source(rel), rel)

    def test_02_mineru_paths_record_a_line(self) -> None:
        for rel in ("ingest/recognize/mineru.py", "ingest/recognize/mineru_whole.py"):
            text = self._source(rel)
            self.assertIn('ai_usage.record(', text, rel)
            self.assertIn('"mineru"', text, rel)

    def test_03_batch_ingest_binds_the_progress_sink(self) -> None:
        text = self._source("ingest/service.py")
        self.assertIn("ai_usage.bind_sink(progress)", text)
        self.assertIn("ai_usage.clear_sink()", text)


class HostChannelTest(unittest.TestCase):
    """宿主只有一处送达口：replyHost；失败现场的 ai_log 由 stage.js 的 fail 提上来。"""

    def test_01_reply_host_docks_ai_log_into_runtime_ledger(self) -> None:
        source = stage_source()
        self.assertIn("Array.isArray(value.ai_log)", source)
        self.assertIn('dock(line, "editor.ai", "info")', source)
        self.assertIn("Array.isArray(detail.ai_log)) payload.ai_log = detail.ai_log", source)


if __name__ == "__main__":
    unittest.main()
