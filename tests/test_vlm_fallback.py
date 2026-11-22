# -*- coding: utf-8 -*-
"""py3.14 离线迁移兜底（#PY314-FALLBACK）：四分支隔离模拟，绝不碰真 engines/。

覆盖：迁移源 ready→真复制＋engine.toml／missing→文案点名先装 MinerU 座／
incomplete（缺 llama-server、缺 ggml-vulkan 两例）→文案点名残缺件／
report 纯读不改全局状态／发动机已装时不再提示装 MinerU。
运行：``.venv/Scripts/python.exe -m unittest tests.test_vlm_fallback``
"""

from __future__ import annotations

try:  # 录题后端已迁入插件：把模块名挂回历史路径供断言复用
    from tests import editor_v2_support  # noqa: F401
except ModuleNotFoundError:  # 直接按脚本路径运行时补一次仓库根
    import sys as _sys, pathlib as _path
    _sys.path.insert(0, str(_path.Path(__file__).resolve().parents[1]))
    from tests import editor_v2_support  # noqa: F401

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app.core import toml_io
from app.core.ingest import vlm_setup


class FallbackTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.addCleanup(self.temp.cleanup)
        patcher = mock.patch.object(vlm_setup.config, "PROJECT_ROOT", self.root)
        patcher.start()
        self.addCleanup(patcher.stop)
        saved_state = {seat: dict(row) for seat, row in vlm_setup._STATE.items()}
        saved_thread = dict(vlm_setup._THREAD)
        self.addCleanup(self._restore, saved_state, saved_thread)
        for seat in vlm_setup._STATE:
            vlm_setup._STATE[seat] = {"state": "idle", "step": "", "message": ""}
            vlm_setup._THREAD[seat] = None

    def _restore(self, state: dict, thread: dict) -> None:
        for seat, row in state.items():
            worker = vlm_setup._THREAD.get(seat)
            if worker is not None and worker is not thread.get(seat):
                worker.join(timeout=10)
            vlm_setup._STATE[seat] = row
            vlm_setup._THREAD[seat] = thread.get(seat)

    def _source_bin(self) -> Path:
        folder = (self.root / "engines" / "mineru" / "Lib" / "site-packages"
                  / vlm_setup.ENGINE_MODULE / "bin")
        folder.mkdir(parents=True)
        return folder

    def _ready_source(self) -> Path:
        folder = self._source_bin()
        (folder / vlm_setup._server_name()).write_bytes(b"server")
        (folder / "ggml-vulkan.dll").write_bytes(b"vulkan")
        (folder / "ggml.dll").write_bytes(b"base")
        info = folder.parent.parent / (vlm_setup.ENGINE_MODULE + "-0.2.1.dist-info")
        info.mkdir()
        (info / "METADATA").write_text("Name: mineru-llama-cpp\n", encoding="utf-8")
        return folder

    def _fail_install(self, seat: str = "qwen") -> str:
        raced = [{"name": "阿里云", "url": "https://aliyun.test/x/", "ok": True, "ms": 90}]
        with mock.patch.object(vlm_setup.mirrors, "race", return_value=raced), \
                mock.patch.object(vlm_setup, "_run", return_value=(1, "connection refused")):
            with self.assertRaises(vlm_setup.VlmSetupError) as caught:
                vlm_setup._install_engine(seat)
        return str(caught.exception)

    def test_ready_source_reports_then_migrates_offline(self) -> None:
        source = self._ready_source()
        report = vlm_setup.engine_fallback_report()
        self.assertEqual(report["state"], "ready")
        self.assertEqual(report["source"], str(source))
        self.assertEqual(report["missing"], [])
        self.assertFalse(report["needs_mineru_first"])
        self.assertIn("engines/mineru", report["advice"])

        self.assertTrue(vlm_setup._migrate_engine("qwen"))
        target = vlm_setup.engine_dir() / "llama-bin"
        self.assertTrue((target / vlm_setup._server_name()).is_file())
        self.assertTrue((target / "ggml-vulkan.dll").is_file())
        marker = toml_io.load(target / "engine.toml", {})
        self.assertEqual(marker["origin"], "engines/mineru 离线迁移")
        self.assertEqual(marker["version"], "0.2.1")
        check = vlm_setup.health()
        self.assertTrue(check["ok"])
        self.assertEqual(check["engine"], "vulkan")
        self.assertIn("迁移", vlm_setup.status("qwen")["message"])

    def test_missing_source_failure_names_mineru_next_step(self) -> None:
        report = vlm_setup.engine_fallback_report()
        self.assertEqual(report["state"], "missing")
        self.assertIsNone(report["source"])
        self.assertTrue(report["needs_mineru_first"])

        message = self._fail_install("qwen")
        for token in ("发动机安装全败", "MinerU", "3.14", "先", "安装",
                      "【模型配置】", "CUDA 专轮国内镜像无货"):
            self.assertIn(token, message)
        self.assertNotIn("已装好", message)
        self.assertFalse((self.root / "engines" / "vlm").exists(), "失败不落盘")

    def test_incomplete_source_missing_server_is_named(self) -> None:
        folder = self._source_bin()
        (folder / "ggml-vulkan.dll").write_bytes(b"vulkan")
        report = vlm_setup.engine_fallback_report()
        self.assertEqual(report["state"], "incomplete")
        self.assertIsNone(report["source"])
        self.assertEqual(report["missing"], ["llama-server 可执行文件"])
        message = self._fail_install("qwen")
        self.assertIn("不完整", message)
        self.assertIn("缺 llama-server 可执行文件", message)
        self.assertIn("重装 MinerU 座", message)

    def test_incomplete_source_missing_vulkan_is_named(self) -> None:
        folder = self._source_bin()
        (folder / vlm_setup._server_name()).write_bytes(b"server")
        report = vlm_setup.engine_fallback_report()
        self.assertEqual(report["state"], "incomplete")
        self.assertEqual(report["missing"], ["ggml-vulkan 运行库"])
        message = self._fail_install("intern")
        self.assertIn("缺 ggml-vulkan 运行库", message)
        self.assertNotIn("llama-server", message.split("发动机不完整", 1)[1])

    def test_report_is_pure_and_keeps_idle_state(self) -> None:
        snapshot = {seat: dict(row) for seat, row in vlm_setup._STATE.items()}
        threads = dict(vlm_setup._THREAD)
        vlm_setup.engine_fallback_report()
        self.assertEqual(vlm_setup._STATE, snapshot)
        self.assertEqual(vlm_setup._THREAD, threads)
        self.assertFalse((self.root / "engines").exists(), "体检只读不建目录")

    def test_start_install_missing_engine_carries_advice(self) -> None:
        missing = {"ok": False, "state": "missing", "version": "", "engine": "",
                   "message": "本地 VLM 发动机未安装（缺 llama-server）。"}
        with mock.patch.object(vlm_setup, "health", return_value=missing), \
                mock.patch.object(vlm_setup, "_install"):
            state = vlm_setup.start_install("minicpm")
            vlm_setup._THREAD["minicpm"].join(timeout=10)
        self.assertEqual(state["step"], "创建隔离环境")
        self.assertIn("engines/vlm/", state["message"])
        self.assertIn("MinerU", state["message"])
        self.assertIn("【模型配置】", state["message"])

    def test_installed_engine_does_not_ask_for_mineru(self) -> None:
        target = vlm_setup.engine_dir() / "llama-bin"
        target.mkdir(parents=True)
        (target / vlm_setup._server_name()).write_bytes(b"stub")
        (target / "ggml.dll").write_bytes(b"stub")
        (target / "ggml-vulkan.dll").write_bytes(b"stub")
        toml_io.write(target / "engine.toml", {"package": vlm_setup.ENGINE_MODULE,
                                               "version": "0.2.3",
                                               "origin": "engines/mineru 离线迁移"})
        report = vlm_setup.engine_fallback_report()
        self.assertFalse(report["needs_mineru_first"])
        self.assertEqual(report["advice"], "")
        check = vlm_setup.health()
        self.assertTrue(check["ok"])
        self.assertEqual(check["engine"], "vulkan")


if __name__ == "__main__":
    unittest.main()
