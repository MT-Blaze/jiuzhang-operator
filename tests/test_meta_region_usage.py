"""参考地区使用频次（pending.db · region_pick_stats）与读写口子的契约。

钉住 2026-12-06 用户拍板的四条：
- 频次只住录题插件自己的 pending.db（v13 新增 region_pick_stats），题库引擎 schema 一个字节不动；
- 选中一次 = pick_count + 1、last_used_at 更新；同一 region_id 连续调用就是累加；
- 读接口一次回全部频次，只回选过的稀疏表（字符串键），3214 条区划不整表灌给前端；
- 未知 / 非法 region_id 静默忽略（200 + recorded=false），绝不 500，也不落一行脏数据。

运行：.venv/Scripts/python.exe -m unittest tests.test_meta_region_usage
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
TOKEN = "region-usage-contract-token"

try:  # 录题后端在插件仓：把模块名挂回历史路径，结构版本直接取插件里的单源常量
    from tests import editor_v2_support  # noqa: F401
except ModuleNotFoundError:  # 直接按脚本路径运行时补一次仓库根
    sys.path.insert(0, str(ROOT))
    from tests import editor_v2_support  # noqa: F401

from app.core.pending import db as pending_db  # noqa: E402


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class RegionUsageApiTest(unittest.TestCase):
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
                        break
            except (urllib.error.URLError, TimeoutError, ConnectionError):
                time.sleep(0.1)
        else:
            raise RuntimeError("服务未在 30 秒内就绪")
        cls.regions = cls._engine_regions()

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

    @classmethod
    def _engine_meta(cls) -> dict:
        request = urllib.request.Request(cls.base + "/api/bank/engine/meta")
        with urllib.request.urlopen(request, timeout=60) as response:
            return json.loads(response.read().decode("utf-8"))

    @classmethod
    def _engine_regions(cls) -> dict[str, dict]:
        rows = cls._engine_meta().get("regions") or []
        return {str(row.get("name")): row for row in rows if isinstance(row, dict)}

    def _picks(self) -> dict[str, int]:
        status, body = self._request("/api/meta/regions/picks")
        self.assertEqual(status, 200, body)
        return body["picks"]

    def _pick(self, region_id, token: str | None = TOKEN) -> tuple[int, dict]:
        return self._request("/api/meta/regions/pick", "POST",
                             {"region_id": region_id}, token=token)

    def _pending_db(self) -> sqlite3.Connection:
        return sqlite3.connect(self.data_dir / "pending.db", timeout=10.0)

    def _pick_row(self, region_id: int):
        con = self._pending_db()
        try:
            return con.execute(
                "SELECT pick_count, last_used_at FROM region_pick_stats WHERE region_id = ?",
                (region_id,),
            ).fetchone()
        finally:
            con.close()

    def _engine_db(self) -> Path:
        found = sorted((self.data_dir / "banks").glob("*.db"))
        self.assertTrue(found, "题库引擎没建库")
        v2 = [path for path in found if path.name.endswith(".v2.db")]
        return (v2 or found)[0]

    def _region_id(self, name: str, level: int) -> int:
        row = self.regions.get(name)
        self.assertIsNotNone(row, f"区划字典里没有 {name}")
        self.assertEqual(int(row["level"]), level, f"{name} 不是 level={level}")
        return int(row["id"])

    # ---------- 1. 迁移与表结构 ----------

    def test_01_pending_db_v13_has_region_pick_stats_and_engine_schema_is_untouched(self) -> None:
        self._engine_meta()  # 先碰一次引擎
        self._picks()        # 再碰一次频次读口，确保 pending.db 已建并升到最新结构
        con = self._pending_db()
        try:
            version = int(con.execute("PRAGMA user_version").fetchone()[0])
            columns = [str(row[1]) for row in con.execute("PRAGMA table_info(region_pick_stats)")]
        finally:
            con.close()
        # 结构版本只认插件 pending/db.py 的单源常量：升版时断言自动跟上。
        self.assertEqual(version, pending_db.SCHEMA_VERSION)
        self.assertEqual(columns, ["region_id", "pick_count", "last_used_at"])
        bank = sqlite3.connect(self._engine_db())
        try:
            tables = {str(row[0]) for row in bank.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'")}
        finally:
            bank.close()
        self.assertNotIn("region_pick_stats", tables, "频次表只许住 pending.db")

    # ---------- 2. 选中一次 +1 ----------

    def test_02_pick_increments_and_returns_new_count(self) -> None:
        daqing = self._region_id("大庆", 2)
        for expected in range(1, 6):
            status, body = self._pick(daqing)
            self.assertEqual(status, 200, body)
            self.assertEqual(body["recorded"], True)
            self.assertEqual(body["region_id"], daqing)
            self.assertEqual(body["pick_count"], expected)
        row = self._pick_row(daqing)
        self.assertIsNotNone(row)
        self.assertEqual(int(row[0]), 5)
        self.assertTrue(row[1], "last_used_at 必须写上")
        self.assertEqual(self._picks().get(str(daqing)), 5)

    # ---------- 3. 读接口：稀疏表 + 字符串键 ----------

    def test_03_read_returns_only_used_regions_with_string_keys(self) -> None:
        heilongjiang = self._region_id("黑龙江", 1)
        status, body = self._pick(heilongjiang)
        self.assertEqual(status, 200, body)
        picks = self._picks()
        self.assertTrue(picks, "至少应该有刚选过的黑龙江")
        for key in picks:
            self.assertIsInstance(key, str, "键一律是字符串，前端按 item.id 直接取")
            self.assertGreaterEqual(int(picks[key]), 1)
        self.assertGreaterEqual(int(picks[str(heilongjiang)]), 1)
        self.assertNotIn("0", picks, "0 次的地区不进稀疏表")
        con = self._pending_db()
        try:
            rows = int(con.execute("SELECT COUNT(*) FROM region_pick_stats").fetchone()[0])
            used = int(con.execute(
                "SELECT COUNT(*) FROM region_pick_stats WHERE pick_count > 0").fetchone()[0])
            total_regions = len(self.regions)
        finally:
            con.close()
        print("\n[地区频次] 区划总数 %d，频次表行数 %d，其中 >0 %d，读回 %d 条"
              % (total_regions, rows, used, len(picks)))
        self.assertEqual(rows, used, "没选过的地区不许落 0 次的行")
        self.assertLess(len(picks), total_regions, "只回稀疏表，不整表灌")

    # ---------- 4. 非法 / 未知编号静默忽略 ----------

    def test_04_unknown_or_invalid_ids_are_ignored_without_a_row(self) -> None:
        status, body = self._pick(999999)
        self.assertEqual(status, 200, body)
        self.assertEqual(body["recorded"], False)
        self.assertIsNone(self._pick_row(999999))
        for bad in ("abc", 0, -3, None, True, 1.5):
            status, body = self._pick(bad)
            self.assertEqual(status, 200, body)
            self.assertEqual(body["recorded"], False, f"非法编号 {bad!r} 不许记上")
        status, _body = self._pick(self._region_id("大庆", 2), token=None)
        self.assertEqual(status, 401, "记频次也是写操作，必须带写令牌")

    # ---------- 5. 频次不写区划字典 ----------

    def test_05_pick_never_touches_dim_regions(self) -> None:
        daqing = self._region_id("大庆", 2)
        con = sqlite3.connect(self._engine_db())
        try:
            before = con.execute(
                "SELECT COUNT(*), name, parent_id, sort_order FROM dim_regions WHERE id = ?",
                (daqing,),
            ).fetchone()
        finally:
            con.close()
        for _ in range(3):
            self.assertEqual(self._pick(daqing)[0], 200)
        con = sqlite3.connect(self._engine_db())
        try:
            after = con.execute(
                "SELECT COUNT(*), name, parent_id, sort_order FROM dim_regions WHERE id = ?",
                (daqing,),
            ).fetchone()
        finally:
            con.close()
        self.assertEqual(before, after, "频次只在 pending.db，区划字典一个字节不动")


if __name__ == "__main__":
    unittest.main()
