"""MinerU 云端上传的线上头契约（mineru-put-fix）。

OSS 签名 URL 没把 Content-Type 签进签名：raw PUT 线上带任何 Content-Type
都 403 SignatureDoesNotMatch（2026-11-19 同 URL 双 PUT 实证，证据见
.system_generated/typst-bench/wire/fix_diag.md）。本模块用本机回环服务器
录「实收请求头」做断言——urllib 自动补 x-www-form-urlencoded 也逃不掉。

运行：``.venv/Scripts/python.exe -m unittest tests.test_mineru_extract``
"""

from __future__ import annotations

try:  # 录题后端已迁入插件：把模块名挂回历史路径供断言复用
    from tests import editor_v2_support  # noqa: F401
except ModuleNotFoundError:  # 直接按脚本路径运行时补一次仓库根
    import sys as _sys, pathlib as _path
    _sys.path.insert(0, str(_path.Path(__file__).resolve().parents[1]))
    from tests import editor_v2_support  # noqa: F401

import sys as _sys
from pathlib import Path as _path

_sys.path.insert(0, str(_path(__file__).resolve().parents[1]))

import io
import json
import threading
import unittest
import urllib.request
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

from app.core import wire
from app.core.ingest.recognize import mineru_download, mineru_extract

SIGNED_QUERY = "Expires=1795171953&OSSAccessKeyId=TESTKEY&Signature=abc%2Fdef%3D"
UPLOAD_PATH = "/upload/obj.png?" + SIGNED_QUERY


def _zip_with_markdown(text: str) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("full.md", text)
    return buffer.getvalue()


class _WireHandler(BaseHTTPRequestHandler):
    legs: list[dict] = []
    put_status = 200

    def _record(self) -> bytes:
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length)
        _WireHandler.legs.append({
            "method": self.command, "path": self.path,
            "headers": {k.lower(): v for k, v in self.headers.items()},
            "body": body,
        })
        return body

    def _json(self, payload: dict, code: int = 200) -> None:
        body = wire.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self) -> None:  # noqa: N802 - http.server 命名约定
        self._record()
        port = self.server.server_address[1]
        self._json({"code": 0, "data": {
            "batch_id": "batch-wire",
            "file_urls": [f"http://127.0.0.1:{port}{UPLOAD_PATH}"],
        }})

    def do_PUT(self) -> None:  # noqa: N802
        self._record()
        if _WireHandler.put_status != 200:
            body = b"<Error><Code>SignatureDoesNotMatch</Code></Error>"
            self.send_response(_WireHandler.put_status)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_response(200)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self) -> None:  # noqa: N802
        self._record()
        if self.path.startswith("/api/v4/extract-results/batch/"):
            port = self.server.server_address[1]
            self._json({"code": 0, "data": {"extract_result": [{
                "state": "done",
                "full_zip_url": f"http://127.0.0.1:{port}/zip",
            }]}})
            return
        blob = _zip_with_markdown("# 第 1 题\n求 $x+1=2$ 的解。")
        self.send_response(200)
        self.send_header("Content-Length", str(len(blob)))
        self.end_headers()
        self.wfile.write(blob)

    def log_message(self, *args) -> None:
        pass


class _FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def sleep(self, seconds: float) -> None:
        self.now += seconds

    def clock(self) -> float:
        return self.now


class UploadWireTest(unittest.TestCase):
    def setUp(self) -> None:
        _WireHandler.legs = []
        _WireHandler.put_status = 200
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _WireHandler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    def _legs(self, method: str) -> list[dict]:
        return [leg for leg in _WireHandler.legs if leg["method"] == method]

    def test_01_capture_catches_urllib_auto_header(self) -> None:
        """ harness 自检：urllib 无显式头会被自动补头，实收断言必须能抓到。"""
        request = urllib.request.Request(
            self.base + UPLOAD_PATH, data=b"probe", method="PUT")
        with urllib.request.urlopen(request, timeout=10) as response:
            response.read()
        put = self._legs("PUT")[0]
        self.assertEqual(put["headers"].get("content-type"),
                         "application/x-www-form-urlencoded")

    def test_02_raw_put_has_no_content_type(self) -> None:
        mineru_extract._put_raw(self.base + UPLOAD_PATH, b"IMG-BYTES", 10)
        put = self._legs("PUT")[0]
        self.assertNotIn("content-type", put["headers"])
        self.assertEqual(put["body"], b"IMG-BYTES")

    def test_03_signed_query_arrives_unpolluted(self) -> None:
        mineru_extract._put_raw(self.base + UPLOAD_PATH, b"x", 10)
        self.assertEqual(self._legs("PUT")[0]["path"], UPLOAD_PATH)

    def test_04_post_json_keeps_application_json(self) -> None:
        mineru_extract._request(self.base + "/api/v4/file-urls/batch",
                                method="POST", token="fixture-key",
                                payload={"files": []})
        post = self._legs("POST")[0]
        self.assertEqual(post["headers"].get("content-type"), "application/json")
        self.assertEqual(post["headers"].get("authorization"), "Bearer fixture-key")

    def test_05_full_flow_wire_contract(self) -> None:
        clock = _FakeClock()
        outcome = mineru_extract.extract(
            "卷.pdf", b"%PDF-1.7 body", self.base, "fixture-key",
            wait=10, sleep=clock.sleep, clock=clock.clock)
        self.assertTrue(outcome["ok"], outcome)
        self.assertIn("求 $x+1=2$", outcome["markdown"])
        put = self._legs("PUT")[0]
        self.assertNotIn("content-type", put["headers"])
        self.assertEqual(put["path"], UPLOAD_PATH)
        self.assertEqual(put["body"], b"%PDF-1.7 body")
        self.assertEqual(self._legs("POST")[0]["headers"].get("content-type"),
                         "application/json")

    def test_06_put_403_fails_without_signature_leak(self) -> None:
        _WireHandler.put_status = 403
        clock = _FakeClock()
        outcome = mineru_extract.extract(
            "卷.pdf", b"%PDF", self.base, "fixture-key",
            wait=10, sleep=clock.sleep, clock=clock.clock)
        self.assertFalse(outcome["ok"])
        self.assertIn("上传原文件失败", outcome["detail"])
        self.assertIn("403", outcome["detail"])
        self.assertNotIn("Signature", outcome["detail"])
        self.assertNotIn(SIGNED_QUERY, outcome["detail"])


class ResultPackImagesTest(unittest.TestCase):
    PNG = b"\x89PNG\r\n\x1a\n" + b"x" * 16

    def _zip(self) -> bytes:
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("full.md", "4. 题干\nA. ![](images/a.png)")
            archive.writestr("images/a.png", self.PNG)
            archive.writestr("images/note.txt", "not an image")
        return buffer.getvalue()

    def test_package_returns_markdown_and_images(self) -> None:
        markdown, images = mineru_download.pick_package(self._zip())
        self.assertIn("4. 题干", markdown)
        self.assertEqual(images, {"images/a.png": self.PNG})

    def test_download_outcome_carries_images(self) -> None:
        outcome = mineru_download.download_markdown(
            "https://m/zip", sleep=lambda _s: None,
            fetch=lambda *_args: self._zip())
        self.assertTrue(outcome["ok"], outcome)
        self.assertEqual(outcome["images"], {"images/a.png": self.PNG})

    def test_content_list_keeps_image_page_and_normalized_bbox(self) -> None:
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("full.md", "2. 题干 ![](images/a.png)")
            archive.writestr("images/a.png", self.PNG)
            archive.writestr("content_list.json", json.dumps([
                {"type": "image", "img_path": "images/a.png",
                 "page_idx": 0, "bbox": [10, 20, 300, 400]},
                {"type": "image", "img_path": "images/a.png",
                 "page_idx": 0, "bbox": [10, 20, 300, 400]},
                {"type": "text", "text": "正文", "page_idx": 0},
            ]))
        markdown, images, layout = mineru_download.pick_package_full(
            buffer.getvalue())
        self.assertIn("2. 题干", markdown)
        self.assertEqual(images, {"images/a.png": self.PNG})
        self.assertEqual(layout, [{"path": "images/a.png", "page_idx": 0,
                                   "bbox": [0.01, 0.02, 0.3, 0.4]}])
        # 旧二元组口径不变。
        self.assertEqual(mineru_download.pick_package(buffer.getvalue())[1],
                         {"images/a.png": self.PNG})

    def test_bad_content_list_falls_back_to_middle_json(self) -> None:
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("full.md", "1. 题干")
            archive.writestr("content_list.json", "not json")
            archive.writestr("middle.json", json.dumps({
                "pdf_info": [{"page_idx": 1, "layout_dets": [
                    {"bbox": [0.1, 0.2, 0.4, 0.6], "img_path": "images/b.jpg"},
                ]}],
            }))
        _markdown, _images, layout = mineru_download.pick_package_full(
            buffer.getvalue())
        self.assertEqual(layout, [{"path": "images/b.jpg", "page_idx": 1,
                                   "bbox": [0.1, 0.2, 0.4, 0.6]}])

    def test_download_outcome_carries_layout(self) -> None:
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("full.md", "1. 题干")
            archive.writestr("images/a.png", self.PNG)
            archive.writestr("content_list.json", json.dumps([
                {"img_path": "images/a.png", "page_idx": 0,
                 "bbox": [0.1, 0.2, 0.4, 0.6]},
            ]))
        outcome = mineru_download.download_markdown(
            "https://m/zip", sleep=lambda _s: None,
            fetch=lambda *_args: buffer.getvalue())
        self.assertTrue(outcome["ok"], outcome)
        self.assertEqual(outcome["layout"], [{"path": "images/a.png",
                                              "page_idx": 0,
                                              "bbox": [0.1, 0.2, 0.4, 0.6]}])


class ResultDownloadRetryTest(unittest.TestCase):
    """结果包下载退避重试：每包 3 次、每次 180s、退避 2s/5s；整卷与单题共用。"""

    def test_retries_three_times_with_backoff(self) -> None:
        sleeps: list[float] = []
        blob = _zip_with_markdown("# 题")
        attempts = {"n": 0}

        def fetch(_attempt, _url, _deadline):
            attempts["n"] += 1
            if attempts["n"] < 3:
                raise TimeoutError("The read operation timed out")
            return blob

        with mock.patch.object(mineru_extract.mineru_download, "_fetch",
                               side_effect=fetch):
            outcome = mineru_extract._download_markdown("https://m/zip", sleeps.append)
        self.assertTrue(outcome["ok"])
        self.assertEqual(sleeps, [2.0, 5.0])
        self.assertEqual(attempts["n"], 3)

    def test_all_attempts_fail_reports_download_failure(self) -> None:
        def fetch(*_args, **_kwargs):
            raise TimeoutError("The read operation timed out")

        with mock.patch.object(mineru_extract.mineru_download, "_fetch",
                               side_effect=fetch) as called:
            outcome = mineru_extract._download_markdown("https://m/zip", lambda _s: None)
        self.assertFalse(outcome["ok"])
        self.assertIn("结果包下载/解压失败", outcome["detail"])
        self.assertIn("timed out", outcome["detail"])
        self.assertEqual(called.call_count, 3)

    def test_empty_markdown_fails_without_retry(self) -> None:
        with mock.patch.object(mineru_extract.mineru_download, "_fetch",
                               return_value=_zip_with_markdown("")) as called:
            outcome = mineru_extract._download_markdown("https://m/zip", lambda _s: None)
        self.assertFalse(outcome["ok"])
        self.assertIn("没有 Markdown", outcome["detail"])
        self.assertEqual(called.call_count, 1)

    def test_single_extract_uses_shared_retry(self) -> None:
        sleeps: list[float] = []
        blob = _zip_with_markdown("# 题")
        zip_calls = {"n": 0}

        def request(url, *, method="GET", token="", payload=None, timeout=30):
            if method == "POST":
                return wire.dumps({"code": 0, "data": {
                    "batch_id": "b1",
                    "file_urls": ["https://m/upload/obj?x=1"]}}).encode("utf-8")
            return wire.dumps({"code": 0, "data": {"extract_result": [{
                "state": "done", "full_zip_url": "https://m/zip"}]}}).encode("utf-8")

        def fetch(_attempt, _url, _deadline):
            zip_calls["n"] += 1
            if zip_calls["n"] < 3:
                raise TimeoutError("The read operation timed out")
            return blob

        with mock.patch.object(mineru_extract, "_request", side_effect=request), \
                mock.patch.object(mineru_extract, "_put_raw"), \
                mock.patch.object(mineru_extract.mineru_download, "_fetch",
                                  side_effect=fetch):
            outcome = mineru_extract.extract(
                "卷.pdf", b"%PDF", "https://m", "k", wait=10,
                sleep=sleeps.append, clock=lambda: 0.0)
        self.assertTrue(outcome["ok"], outcome)
        self.assertEqual(zip_calls["n"], 3)
        self.assertIn(2.0, sleeps)
        self.assertIn(5.0, sleeps)


if __name__ == "__main__":
    unittest.main()