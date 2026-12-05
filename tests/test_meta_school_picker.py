"""学校选择器后端：全称 + 简称检索、地区联动、简称写回与冲突拦截。

钉住五件事（2026-12-05 用户五条）：
- 简称能搜到（dim_schools 出厂 347 行并进检索池），全称也能搜；
- 模糊口径：忽略空格与「市 / 省 / 区 / 县」、「第」，「哈尔滨三中」认得出「哈尔滨市第三中学校」；
- 前缀优先：搜「哈」时简称前缀命中的排在前面；
- 简称写回：没有简称的学校写回 dim_schools.short_name，code 沿用引擎号，不另起一行；
- 同一个 region 下简称撞车按原话 409，一个简称绝不指向两所学校。

运行：.venv/Scripts/python.exe -m unittest tests.test_meta_school_picker
"""

from __future__ import annotations

import json
import os
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOKEN = "school-picker-contract-token"

TARGET = {"full_name": "哈尔滨市第三中学校", "short_name": "哈三中", "code": "sch_b84fa1fe44d"}
PLACEHOLDER = {"full_name": "尚志中学", "code": "sch_ef37a67560d"}
CONFLICT_TEXT = "❌ 简称冲突，已被【哈尔滨市第三中学校】占用"


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class SchoolPickerApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = tempfile.TemporaryDirectory()
        root = Path(cls.tmp.name)
        cls.data_dir = root / "data"
        cls.data_dir.mkdir(parents=True, exist_ok=True)
        cls.port = _free_port()
        env = os.environ.copy()
        env["JZO_DATA_DIR"] = str(cls.data_dir)
        env["JZO_PLUGINS_DIR"] = str(ROOT.parent / "jiuzhang-plugins" / "src")
        env["JZO_LOCAL_TOKEN"] = TOKEN
        for key in ("JZO_AI_API_KEY", "JZO_BAILIAN_API_KEY",
                    "JZO_SILICONFLOW_API_KEY", "JZO_OLLAMA_API_KEY"):
            env[key] = ""
        cls.process = subprocess.Popen(
            [
                sys.executable, "-m", "uvicorn", "app.main:app",
                "--host", "127.0.0.1", "--port", str(cls.port),
                "--log-level", "warning",
            ],
            cwd=str(ROOT), env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        )
        cls.base = f"http://127.0.0.1:{cls.port}"
        deadline = time.time() + 30
        while time.time() < deadline:
            if cls.process.poll() is not None:
                output = cls.process.stdout.read() if cls.process.stdout else ""
                raise RuntimeError("服务提前退出：\n" + output)
            try:
                with urllib.request.urlopen(cls.base + "/healthz", timeout=0.5) as response:
                    if response.status == 200:
                        return
            except (urllib.error.URLError, TimeoutError, ConnectionError):
                time.sleep(0.1)
        raise RuntimeError("服务未在 30 秒内就绪")

    @classmethod
    def tearDownClass(cls) -> None:
        cls.process.terminate()
        try:
            cls.process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            cls.process.kill()
        cls.tmp.cleanup()

    # ---------- 基础设施 ----------

    def _request(self, path: str, method: str = "GET", body=None,
                 token: str | None = TOKEN) -> tuple[int, object]:
        request = urllib.request.Request(
            self.base + urllib.parse.quote(path, safe="/?=&"), method=method)
        data = None
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            request.add_header("Content-Type", "application/json")
        if token:
            request.add_header("X-JZO-Token", token)
        try:
            with urllib.request.urlopen(request, data=data, timeout=30) as response:
                raw = response.read()
                return response.status, (json.loads(raw.decode("utf-8")) if raw else None)
        except urllib.error.HTTPError as error:
            try:
                raw = error.read()
                return error.code, (json.loads(raw.decode("utf-8")) if raw else None)
            finally:
                error.close()

    def _search(self, term: str, limit: int = 8) -> list[dict]:
        # 查询串里的中文交给 _request 统一百分号编码；这里先 encode 会二次编码。
        status, body = self._request("/api/meta/schools?q=" + term + "&limit=" + str(limit))
        self.assertEqual(status, 200, body)
        return body["schools"]

    def _school_db(self) -> sqlite3.Connection:
        found = sorted((self.data_dir / "banks").glob("*.db"))
        self.assertTrue(found, "题库引擎没建库")
        # v2 才是 35 表那本；老库没有 dim_schools。
        target = [path for path in found if path.name.endswith(".v2.db")] or found
        return sqlite3.connect(target[0])

    def _short_in_engine(self, name: str) -> tuple[str, str] | None:
        con = self._school_db()
        try:
            row = con.execute(
                "SELECT code, short_name FROM dim_schools WHERE name = ?", (name,)).fetchone()
        finally:
            con.close()
        return (str(row[0]), str(row[1])) if row else None

    # ---------- 1. 简称 / 全称都能搜 ----------

    def test_01_short_name_finds_the_school_with_region(self) -> None:
        rows = self._search("哈三中")
        self.assertTrue(rows, "简称搜不到学校")
        hit = rows[0]
        self.assertEqual(hit["full_name"], TARGET["full_name"])
        self.assertEqual(hit["short_name"], TARGET["short_name"])
        self.assertEqual(hit["id"], TARGET["code"])
        self.assertEqual(hit["region"], "哈尔滨")
        self.assertEqual(hit["province"], "黑龙江")
        self.assertTrue(hit["has_short"])

    def test_02_full_name_finds_the_same_school(self) -> None:
        rows = self._search("哈尔滨市第三中学校")
        self.assertTrue(rows)
        self.assertEqual(rows[0]["id"], TARGET["code"])
        self.assertEqual(rows[0]["short_name"], TARGET["short_name"])

    # ---------- 2. 模糊口径与前缀优先 ----------

    def test_03_fuzzy_ignores_city_suffix_and_ordinal(self) -> None:
        rows = self._search("哈尔滨三中")
        self.assertTrue(rows, "「哈尔滨三中」应认得出「哈尔滨市第三中学校」")
        self.assertEqual(rows[0]["id"], TARGET["code"])

    def test_04_prefix_hits_rank_before_substring_hits(self) -> None:
        rows = self._search("哈", limit=8)
        self.assertGreaterEqual(len(rows), 6)
        heads = [row["short_name"] for row in rows[:6]]
        for name in heads:
            self.assertTrue(name.startswith("哈"), name)
        # 前缀命中的都是「哈X中」这种真简称，不是靠全称里的某个「哈」混进来的。
        self.assertTrue(all(name.endswith("中") for name in heads), heads)

    # ---------- 3. 简称写回 ----------

    def test_05_same_region_conflict_blocks_with_the_exact_sentence(self) -> None:
        # 尚志中学与哈三中同属哈尔滨（region 66）：简称不许撞。
        # 这一条必须排在写回之前：写回以后这所学校就有真简称了，走的是「只读」那道闸。
        status, body = self._request(
            "/api/meta/schools", "POST",
            {"full_name": PLACEHOLDER["full_name"], "short_name": "哈三中"})
        self.assertEqual(status, 409, body)
        detail = body["detail"]
        self.assertEqual(detail["code"], "short_name_conflict")
        self.assertEqual(detail["message"], CONFLICT_TEXT)
        self.assertEqual(detail["existing_full_name"], TARGET["full_name"])

    def test_06_write_back_updates_dim_schools_and_keeps_the_engine_code(self) -> None:
        before = self._short_in_engine(PLACEHOLDER["full_name"])
        self.assertIsNotNone(before)
        self.assertEqual(before[1], PLACEHOLDER["full_name"], "这所学校应是「没有简称」的行")
        status, body = self._request(
            "/api/meta/schools", "POST",
            {"full_name": PLACEHOLDER["full_name"], "short_name": "尚志"})
        self.assertIn(status, (200, 201), body)
        self.assertEqual(body["school"]["id"], PLACEHOLDER["code"], "不许另签发一个号")
        self.assertEqual(body["school"]["short_name"], "尚志")
        self.assertTrue(body.get("ai_log"), "字典写入必须留一条运行日志")
        after = self._short_in_engine(PLACEHOLDER["full_name"])
        self.assertEqual(after, (PLACEHOLDER["code"], "尚志"))
    def test_07_existing_short_name_is_never_rewritten(self) -> None:
        # 先照原简称登记一次（选中学校时底座就是这么落到工作区字典的），
        # 之后这所学校在工作区里就有真简称了：任何改写都必须被拦下。
        status, adopted = self._request(
            "/api/meta/schools", "POST",
            {"full_name": TARGET["full_name"], "short_name": TARGET["short_name"]})
        self.assertIn(status, (200, 201), adopted)
        status, body = self._request(
            "/api/meta/schools", "POST",
            {"full_name": TARGET["full_name"], "short_name": "哈三中新"})
        self.assertEqual(status, 400, body)
        self.assertIn("已有简称", str(body.get("detail") or ""))
        self.assertEqual(self._short_in_engine(TARGET["full_name"])[1], TARGET["short_name"])

    def test_08_new_school_gets_region_from_its_name(self) -> None:
        name = "哈尔滨市九章测试新建中学校"
        status, body = self._request(
            "/api/meta/schools", "POST", {"full_name": name, "short_name": "九章测试"})
        self.assertEqual(status, 201, body)
        con = self._school_db()
        try:
            row = con.execute(
                "SELECT code, short_name, region_id FROM dim_schools WHERE name = ?",
                (name,)).fetchone()
            city = con.execute(
                "SELECT name, parent_id FROM dim_regions WHERE id = ?", (row[2],)).fetchone()
        finally:
            con.close()
        self.assertEqual(row[1], "九章测试")
        self.assertEqual(row[0], body["school"]["id"])
        self.assertEqual(city[0], "哈尔滨", "全称里的「哈尔滨」应写回 region_id")
        self.assertIsNotNone(city[1])


if __name__ == "__main__":
    unittest.main()
