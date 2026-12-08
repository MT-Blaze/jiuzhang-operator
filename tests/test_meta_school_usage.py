"""学校使用频次（pending.db · school_pick_stats）与候选排序的契约。

钉住 2026-12-05 用户拍板的五条：
- 频次只住录题插件自己的 pending.db（v12 新增 school_pick_stats），题库引擎 schema 一个字节不动；
- 选中一次 = pick_count + 1、last_used_at 更新；同一 code 连续调用就是累加；
- 检索排序先按 pick_count 降序，次数相同再回到原来的拼音 / 长度规则；
- 频次只换次序，不扩大命中面：搜不到的学校仍然搜不到；
- 不存在的 code 静默忽略（200 + recorded=false），绝不 500，也不落一行脏数据。

运行：``.venv/Scripts/python.exe -m unittest tests.test_meta_school_usage``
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
TOKEN = "school-usage-contract-token"

try:  # 录题后端在插件仓：把模块名挂回历史路径，结构版本直接取插件里的单源常量
    from tests import editor_v2_support  # noqa: F401
except ModuleNotFoundError:  # 直接按脚本路径运行时补一次仓库根
    sys.path.insert(0, str(ROOT))
    from tests import editor_v2_support  # noqa: F401

from app.core.pending import db as pending_db  # noqa: E402

# 出厂种子里的两所真实学校：频次只影响排序，必须仍然搜得到。
DAQING = {"full_name": "大庆实验中学", "short_name": "大庆实验", "code": "sch_a9098c8a17e"}


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class SchoolUsageApiTest(unittest.TestCase):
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

    def _search(self, term: str = "", limit: int = 30) -> list[dict]:
        status, body = self._request(
            "/api/meta/schools?q=" + term + "&limit=" + str(limit))
        self.assertEqual(status, 200, body)
        return body["schools"]

    def _create(self, full_name: str, short_name: str = "") -> tuple[int, dict]:
        return self._request("/api/meta/schools", "POST",
                             {"full_name": full_name, "short_name": short_name})

    def _pick(self, code: str, token: str | None = TOKEN) -> tuple[int, dict]:
        return self._request("/api/meta/schools/pick", "POST", {"code": code}, token=token)

    def _pending_db(self) -> sqlite3.Connection:
        return sqlite3.connect(self.data_dir / "pending.db", timeout=10.0)

    def _school_count(self) -> int:
        con = self._pending_db()
        try:
            return int(con.execute("SELECT COUNT(*) FROM schools").fetchone()[0])
        finally:
            con.close()

    def _pick_count(self, code: str) -> int | None:
        con = self._pending_db()
        try:
            row = con.execute(
                "SELECT pick_count FROM school_pick_stats WHERE code = ?", (code,)
            ).fetchone()
        finally:
            con.close()
        return int(row[0]) if row else None

    def _new_school(self, suffix: str, short: str) -> dict:
        full = "九章频次测试" + suffix + "学校"
        status, body = self._create(full, short)
        self.assertIn(status, (200, 201), body)
        return body["school"]

    # ---------- 1. 迁移与表结构 ----------

    def test_01_pending_db_has_pick_stats_and_engine_schema_is_untouched(self) -> None:
        self._search("哈三中")  # 先碰一次字典，确保 pending.db 已建
        con = self._pending_db()
        try:
            version = int(con.execute("PRAGMA user_version").fetchone()[0])
            columns = [str(row[1]) for row in con.execute("PRAGMA table_info(school_pick_stats)")]
        finally:
            con.close()
        # v12 建的学校频次表，v13 又加了地区频次表；当前结构版本取插件单源常量。
        self.assertEqual(version, pending_db.SCHEMA_VERSION)
        self.assertEqual(columns, ["code", "pick_count", "last_used_at"])
        found = sorted((self.data_dir / "banks").glob("*.db"))
        self.assertTrue(found, "题库引擎没建库")
        target = [path for path in found if path.name.endswith(".v2.db")] or found
        bank = sqlite3.connect(target[0])
        try:
            tables = {str(row[0]) for row in bank.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'")}
        finally:
            bank.close()
        self.assertNotIn("school_pick_stats", tables, "频次表只许住 pending.db")

    # ---------- 2. 频次排序 ----------

    def test_02_candidates_sort_by_pick_count_desc(self) -> None:
        first = self._new_school("甲", "频次甲")
        second = self._new_school("乙", "频次乙")
        before = [row["id"] for row in self._search("频次测试")]
        self.assertEqual(self._pick(first["id"], token=None)[0], 401,
                         "记频次也是写操作，必须带写令牌")
        status, body = self._pick(first["id"])
        self.assertEqual(status, 200, body)
        self.assertEqual(body["recorded"], True)
        for _ in range(5):
            status, body = self._pick(second["id"])
            self.assertEqual(status, 200, body)
            self.assertEqual(body["recorded"], True)
        after_rows = self._search("频次测试")
        after = [row["id"] for row in after_rows]
        print("\n[频次排序] 选中前：", before)
        print("[频次排序] 甲x1 / 乙x5 后：",
              [(row["id"], row["pick_count"]) for row in after_rows])
        self.assertEqual(after[0], second["id"], "被选 5 次的学校必须排第一")
        self.assertEqual(after[1], first["id"])
        self.assertEqual(after_rows[0]["pick_count"], 5)
        self.assertEqual(after_rows[1]["pick_count"], 1)
        self.assertEqual(self._pick_count(second["id"]), 5)

    def test_03_equal_pick_counts_keep_the_original_order(self) -> None:
        third = self._new_school("丙", "频次丙")
        fourth = self._new_school("丁", "频次丁")
        wanted = {third["id"], fourth["id"]}

        def pair_order() -> list[str]:
            return [row["id"] for row in self._search("频次测试", limit=30)
                    if row["id"] in wanted]

        before = pair_order()
        for code in (third["id"], fourth["id"]):
            for _ in range(3):
                self.assertEqual(self._pick(code)[0], 200)
        after = pair_order()
        print("[频次同分] 选中前：", before, "各 3 次后：", after)
        self.assertEqual(after, before, "次数相同时必须保持原来的拼音 / 长度次序")

    # ---------- 3. 频次不改命中面 ----------

    def test_04_frequency_never_widens_the_match_set(self) -> None:
        for _ in range(4):
            self.assertEqual(self._pick(DAQING["code"])[0], 200)
        rows = self._search("哈三中")
        self.assertTrue(rows)
        self.assertNotIn(DAQING["code"], [row["id"] for row in rows],
                         "大庆实验被选过也不能挤进「哈三中」的命中集")
        self.assertEqual(self._search("九章不存在的学校"), [])

    # ---------- 4. 未知 / 非法编号 ----------

    def test_05_unknown_code_is_ignored_without_a_row(self) -> None:
        status, body = self._pick("sch_doesnotexist000")
        self.assertEqual(status, 200, body)
        self.assertEqual(body["recorded"], False)
        self.assertIsNone(self._pick_count("sch_doesnotexist000"))
        status, body = self._pick("not-a-school-code")
        self.assertEqual(status, 200, body)
        self.assertEqual(body["recorded"], False)

    # ---------- 5. 建档本身不记频次（选中才记） ----------

    def test_06_create_is_idempotent_and_does_not_touch_frequency(self) -> None:
        full = "九章频次测试戊学校"
        status, created = self._create(full, "频次戊")
        self.assertEqual(status, 201, created)
        count_before = self._school_count()
        status, again = self._create(full, "频次戊")
        self.assertIn(status, (200, 201), again)
        self.assertEqual(again["school"]["id"], created["school"]["id"])
        self.assertEqual(self._school_count(), count_before)
        self.assertIsNone(self._pick_count(created["school"]["id"]),
                          "建档不是选中：频次必须等 meta.school_pick 来记")

    # ---------- 6. 建档失败不污染字典 ----------

    def test_07_conflict_keeps_dictionary_unchanged(self) -> None:
        status, body = self._create("九章频次测试己学校", "九章冲突简称")
        self.assertEqual(status, 201, body)
        count_before = self._school_count()
        status, body = self._create("九章频次测试庚学校", "九章冲突简称")
        self.assertEqual(status, 409, body)
        self.assertEqual(body["detail"]["code"], "short_name_conflict")
        self.assertEqual(self._school_count(), count_before)
        self.assertEqual(self._search("九章频次测试庚学校"), [], "冲突时不许落下半所学校")


if __name__ == "__main__":
    unittest.main()
