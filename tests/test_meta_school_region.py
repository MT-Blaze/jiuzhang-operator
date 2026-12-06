"""学校建档的地区口径（dim_schools.region / region_id）契约。

钉住 2026-12-05 用户拍板的三条：
- 表单选的地区要真的落库：region = 省核心名 + 第二级核心名（去「省 / 市 / 县 / 区」后缀），
  region_id 由题库引擎按同一口径反查，必须与所选省市一致；
- 只选到省就只写省名，region_id 落省级行（直辖市只有省一级，不再往下编）；
- 没传 region 时沿用旧口径：从全称里认得出就认，认不出就留空——不加表列、不改 schema。

运行：.venv/Scripts/python.exe -m unittest tests.test_meta_school_region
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
TOKEN = "school-region-contract-token"
# dim_schools 的真实列：本测试顺手钉住「没有偷偷加列」。
SCHOOL_COLUMNS = ["id", "name", "short_name", "code", "region", "region_id", "textbook_id",
                   "initials", "pinyin", "short_initials", "short_pinyin"]  # v23 拼音列


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class SchoolRegionApiTest(unittest.TestCase):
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

    def _create(self, full_name: str, short_name: str = "",
                region: str = "") -> tuple[int, dict]:
        payload = {"full_name": full_name, "short_name": short_name}
        if region:
            payload["region"] = region
        return self._request("/api/meta/schools", "POST", payload)

    def _bank_db(self) -> sqlite3.Connection:
        found = sorted((self.data_dir / "banks").glob("*.db"))
        self.assertTrue(found, "题库引擎没建库")
        target = [path for path in found if path.name.endswith(".v2.db")] or found
        return sqlite3.connect(target[0], timeout=10.0)

    def _region_row(self, name: str, level: int) -> tuple[int, str]:
        con = self._bank_db()
        try:
            row = con.execute(
                "SELECT id, name FROM dim_regions WHERE name = ? AND level = ?",
                (name, level),
            ).fetchone()
        finally:
            con.close()
        self.assertIsNotNone(row, f"区划字典里没有 {name}（level={level}）")
        return int(row[0]), str(row[1])

    def _school_row(self, code: str) -> dict:
        con = self._bank_db()
        con.row_factory = sqlite3.Row
        try:
            row = con.execute(
                "SELECT name, short_name, code, region, region_id FROM dim_schools"
                " WHERE code = ?", (code,),
            ).fetchone()
        finally:
            con.close()
        self.assertIsNotNone(row, f"dim_schools 里没有 code={code}")
        return dict(row)

    # ---------- 1. 显式地区落库 ----------

    def test_01_explicit_province_and_city_are_persisted_with_matching_region_id(self) -> None:
        status, body = self._create("九章地区测试甲学校", "地区甲", "黑龙江大庆")
        self.assertEqual(status, 201, body)
        code = body["school"]["id"]
        row = self._school_row(code)
        print("\n[地区落库] ", row)
        city_id, city_name = self._region_row("大庆", 2)
        province_id, province_name = self._region_row("黑龙江", 1)
        self.assertEqual(row["region"], "黑龙江大庆")
        self.assertEqual(row["region_id"], city_id, "region_id 必须是所选市级行")
        self.assertNotEqual(row["region_id"], province_id)
        self.assertEqual(city_name, "大庆")
        self.assertEqual(province_name, "黑龙江")
        # 检索回执也要带得回地区：界面靠它回显与做同地区简称校验。
        status, found = self._request("/api/meta/schools?q=九章地区测试甲学校")
        self.assertEqual(status, 200, found)
        hit = [item for item in found["schools"] if item["id"] == code]
        self.assertTrue(hit, "刚建档的学校必须立刻搜得到")
        # 检索回执的地区是按 region_id 现查的（市 / 省两件套）：界面靠它回显与做同地区校验。
        self.assertEqual(hit[0]["region"], "大庆")
        self.assertEqual(hit[0]["province"], "黑龙江")
        self.assertEqual(hit[0]["region_id"], city_id)

    def test_02_province_only_falls_back_to_the_province_row(self) -> None:
        status, body = self._create("九章地区测试乙学校", "地区乙", "黑龙江")
        self.assertEqual(status, 201, body)
        row = self._school_row(body["school"]["id"])
        print("[只选到省] ", row)
        province_id, _ = self._region_row("黑龙江", 1)
        self.assertEqual(row["region"], "黑龙江")
        self.assertEqual(row["region_id"], province_id)

    def test_03_explicit_region_wins_over_the_name_guess(self) -> None:
        # 校名里写着「哈尔滨」，表单却选了「大庆」：以老师当场选的为准，绝不按名字改回去。
        status, body = self._create("九章哈尔滨测试丙学校", "地区丙", "黑龙江大庆")
        self.assertEqual(status, 201, body)
        row = self._school_row(body["school"]["id"])
        city_id, _ = self._region_row("大庆", 2)
        self.assertEqual(row["region"], "黑龙江大庆")
        self.assertEqual(row["region_id"], city_id)

    # ---------- 2. 旧口径：不传 region 仍从名字里认 ----------

    def test_04_without_region_the_name_is_still_recognised(self) -> None:
        status, body = self._create("哈尔滨市第三中学校", "哈三中")
        self.assertIn(status, (200, 201), body)
        row = self._school_row(body["school"]["id"])
        print("[未传 region] ", row)
        harbin_id, _ = self._region_row("哈尔滨", 2)
        self.assertEqual(row["region_id"], harbin_id, "旧口径仍要从校名认出哈尔滨")

    # ---------- 3. 不加表列 ----------

    def test_05_dim_schools_keeps_its_columns(self) -> None:
        con = self._bank_db()
        try:
            columns = [str(row[1]) for row in con.execute("PRAGMA table_info(dim_schools)")]
        finally:
            con.close()
        print("\n[dim_schools 列] ", columns)
        # v23 加了四列拼音（initials/pinyin/short_initials/short_pinyin），其余列不许再动。
        self.assertEqual(columns, SCHOOL_COLUMNS, "dim_schools 列与 v23 约定不符")


if __name__ == "__main__":
    unittest.main()
