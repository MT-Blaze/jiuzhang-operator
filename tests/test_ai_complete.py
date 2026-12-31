"""底座最小通用 AI 调用口（/api/ai/complete）契约测试。

守：复用 AI 配置中心（解题 → 元数据 → 首个可用账号）与预置档回落；密钥只从环境/工作区
.env 读且不出现在返回值；未配置时抛 AiUnavailable（路由映射 400 人话），不伪造模型结果。

运行：``.venv/Scripts/python.exe -m unittest tests.test_ai_complete``
"""

from __future__ import annotations

import io
import json
import unittest
from unittest import mock

from app.api import ai as ai_api


class FakeResponse:
    def __init__(self, payload: dict) -> None:
        self._body = json.dumps(payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self) -> bytes:
        return self._body


class ResolveBindingTest(unittest.TestCase):
    def test_01_uses_ai_center_solve_assignment(self) -> None:
        state = {
            "accounts": [{"id": "acc_0123456789", "name": "我的账号", "base_url": "https://api.example.test/v1"}],
            "assignments": {"solve": {"account_id": "acc_0123456789", "model": "deepseek-chat"}},
        }
        with mock.patch.object(ai_api, "_ai_center_state", return_value=state), \
                mock.patch.object(ai_api, "_secret", return_value="sk-secret"):
            binding = ai_api.resolve_binding()
        self.assertEqual(binding.base_url, "https://api.example.test/v1")
        self.assertEqual(binding.model, "deepseek-chat")
        self.assertEqual(binding.api_key, "sk-secret")
        self.assertEqual(binding.label, "我的账号")

    def test_02_falls_back_to_meta_then_any_account(self) -> None:
        state = {
            "accounts": [{"id": "acc_aaaaaaaaaa", "name": "备用", "base_url": "https://b.test/v1"}],
            "assignments": {"solve": {"account_id": "acc_missing", "model": "m"},
                            "meta": {"account_id": "acc_aaaaaaaaaa", "model": "meta-model"}},
        }
        with mock.patch.object(ai_api, "_ai_center_state", return_value=state), \
                mock.patch.object(ai_api, "_secret", return_value="k"):
            self.assertEqual(ai_api.resolve_binding().model, "meta-model")
            any_account = ai_api.resolve_binding("explicit-model")
            self.assertEqual(any_account.model, "explicit-model")

    def test_03_env_preset_fallback_and_unavailable(self) -> None:
        with mock.patch.object(ai_api, "_ai_center_state", return_value={"accounts": [], "assignments": {}}), \
                mock.patch.dict("os.environ", {"JZO_AI_BASE_URL": "https://env.test/v1",
                                               "JZO_AI_MODEL": "env-model"}, clear=False), \
                mock.patch.object(ai_api, "_secret", return_value="env-key"):
            binding = ai_api.resolve_binding()
        self.assertEqual(binding.model, "env-model")
        with mock.patch.object(ai_api, "_ai_center_state", return_value={"accounts": [], "assignments": {}}), \
                mock.patch.dict("os.environ", {"JZO_AI_BASE_URL": "", "JZO_AI_MODEL": ""}, clear=False), \
                mock.patch.object(ai_api, "_secret", return_value=""):
            with self.assertRaises(ai_api.AiUnavailable) as caught:
                ai_api.resolve_binding()
        self.assertIn("AI 未配置", str(caught.exception))


class CompleteCallTest(unittest.TestCase):
    def test_01_returns_content_and_never_echoes_key(self) -> None:
        binding = ai_api.AiBinding("https://api.example.test/v1", "sk-super-secret", "model-x", "账号")
        response = FakeResponse({
            "model": "model-x-actual",
            "choices": [{"message": {"content": "{\"selected_ids\":[\"q_00000001\"]}"}}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5},
        })
        with mock.patch.object(ai_api.urllib.request, "urlopen", return_value=response) as mocked:
            result = ai_api._complete(binding, "sys", "prompt", temperature=0.2, max_tokens=500)
        self.assertEqual(result["content"], "{\"selected_ids\":[\"q_00000001\"]}")
        self.assertEqual(result["model"], "model-x-actual")
        self.assertNotIn("sk-super-secret", json.dumps(result))
        request = mocked.call_args.args[0]
        self.assertEqual(request.full_url, "https://api.example.test/v1/chat/completions")
        self.assertEqual(request.get_header("Authorization"), "Bearer sk-super-secret")

    def test_02_empty_choice_is_error(self) -> None:
        binding = ai_api.AiBinding("https://api.example.test/v1", "k", "m", "a")
        with mock.patch.object(ai_api.urllib.request, "urlopen", return_value=FakeResponse({"choices": []})):
            with self.assertRaises(ai_api.AiUnavailable):
                ai_api._complete(binding, "s", "p", temperature=0.2, max_tokens=10)

    def test_03_router_exposes_post_complete(self) -> None:
        paths = {route.path for route in ai_api.router.routes}
        self.assertIn("/api/ai/complete", paths)

    def test_04_disables_thinking_for_known_providers(self) -> None:
        cases = [
            (ai_api.AiBinding("https://token-plan.cn-beijing.maas.aliyuncs.com/compatible-mode/v1", "k", "deepseek-v4.1-flash-1214", "阿里百炼"),
             {"enable_thinking": False}),
            (ai_api.AiBinding("https://api.deepseek.com/v1", "k", "deepseek-v4", "DeepSeek"),
             {"thinking": {"type": "disabled"}}),
            (ai_api.AiBinding("https://dash.test/v1", "k", "qwen3-max", "通义"),
             {"enable_thinking": False}),
        ]
        for binding, expected in cases:
            response = FakeResponse({"choices": [{"message": {"content": "OK"}, "finish_reason": "stop"}]})
            with mock.patch.object(ai_api.urllib.request, "urlopen", return_value=response) as mocked:
                ai_api._complete(binding, "sys", "prompt", temperature=0.2, max_tokens=500)
            sent = json.loads(mocked.call_args.args[0].data.decode("utf-8"))
            for key, value in expected.items():
                self.assertEqual(sent.get(key), value, (binding.model, sent))
            self.assertNotIn("reasoning_effort", sent)
        unknown = ai_api.AiBinding("https://api.example.test/v1", "k", "model-x", "未知")
        response = FakeResponse({"choices": [{"message": {"content": "OK"}, "finish_reason": "stop"}]})
        with mock.patch.object(ai_api.urllib.request, "urlopen", return_value=response) as mocked:
            ai_api._complete(unknown, "sys", "prompt", temperature=0.2, max_tokens=500)
        sent = json.loads(mocked.call_args.args[0].data.decode("utf-8"))
        self.assertNotIn("enable_thinking", sent)
        self.assertNotIn("thinking", sent)

    def test_05_disabled_thinking_can_be_opted_out(self) -> None:
        binding = ai_api.AiBinding("https://token-plan.cn-beijing.maas.aliyuncs.com/compatible-mode/v1", "k", "deepseek-v4.1-flash-1214", "阿里百炼")
        response = FakeResponse({"choices": [{"message": {"content": "OK"}, "finish_reason": "stop"}]})
        with mock.patch.object(ai_api.urllib.request, "urlopen", return_value=response) as mocked:
            ai_api._complete(binding, "sys", "prompt", temperature=0.2, max_tokens=500,
                             disable_thinking=False)
        sent = json.loads(mocked.call_args.args[0].data.decode("utf-8"))
        self.assertNotIn("enable_thinking", sent)

    def test_06_empty_content_from_reasoning_truncation_is_explained(self) -> None:
        binding = ai_api.AiBinding("https://api.example.test/v1", "k", "m", "a")
        response = FakeResponse({"choices": [{"finish_reason": "length", "message": {
            "content": "", "reasoning_content": "思考过程占满了全部输出预算"}}]})
        with mock.patch.object(ai_api.urllib.request, "urlopen", return_value=response):
            with self.assertRaises(ai_api.AiUnavailable) as caught:
                ai_api._complete(binding, "s", "p", temperature=0.2, max_tokens=1600)
        message = str(caught.exception)
        self.assertIn("finish_reason=length", message)
        self.assertIn("max_tokens", message)


if __name__ == "__main__":
    unittest.main()
