"""学校字典「修改学校」：按 school_id 改全称 / 简称 / 地区，ID 与关联不变。

钉住 2026-12-18 用户需求：
- 修改当前选中学校走同一套建档校验，但同全称 / 同简称只拦别的学校，自己改自己不冲突；
- 学校编号（sch_ 号 = dim_schools.code）保持不变，题库按 ID 的关联不受影响；
- 简称 / 全称 / 地区更新后工作区字典与引擎 dim_schools 同步（含拼音重算）；
- 修改不传地区时保留学校原地区，不被新全称带偏；
- 审计行随 ai_log 回传。

运行：.venv/Scripts/python.exe -m unittest tests.test_meta_school_update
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
TOKEN = "school-update-contract-token"
HAERBIN = {"full_name": "哈尔滨市第三中学校", "short_name": "哈三中", "code": "sch_b84fa1fe44d"}


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class SchoolUpdateApiTest(unittest.TestCase):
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
                region: str = "") -> dict:
        payload = {"full_name": full_name, "short_name": short_name}
        if region:
            payload["region"] = region
        status, body = self._request("/api/meta/schools", "POST", payload)
        self.assertIn(status, (200, 201), body)
        return body["school"]

    def _update(self, school_id: str, full_name: str, short_name: str = "",
                region: str = "") -> tuple[int, dict]:
        payload = {"id": school_id, "full_name": full_name, "short_name": short_name}
        if region:
            payload["region"] = region
        return self._request("/api/meta/schools/update", "POST", payload)

    def _search(self, term: str) -> list[dict]:
        status, body = self._request("/api/meta/schools?q=" + term + "&limit=8")
        self.assertEqual(status, 200, body)
        return body["schools"]

    def _engine_row(self, code: str) -> dict:
        found = sorted((self.data_dir / "banks").glob("*.db"))
        self.assertTrue(found, "题库引擎没建库")
        target = [path for path in found if path.name.endswith(".v2.db")] or found
        con = sqlite3.connect(target[0])
        con.row_factory = sqlite3.Row
        try:
            row = con.execute(
                "SELECT name, short_name, code, region, region_id,"
                " initials, pinyin, short_initials, short_pinyin"
                " FROM dim_schools WHERE code = ?", (code,)
            ).fetchone()
        finally:
            con.close()
        self.assertIsNotNone(row, f"dim_schools 里没有 code={code}")
        return dict(row)

    def test_01_update_full_and_short_keeps_school_id(self) -> None:
        school = self._create("九章修改测试甲学校", "修改甲", "黑龙江大庆")
        code = school["id"]
        before = self._engine_row(code)
        status, body = self._update(code, "九章修改测试甲学校（新）", "修改甲新")
        self.assertEqual(status, 200, body)
        self.assertEqual(body["school"]["id"], code, "修改学校不许换编号")
        self.assertEqual(body["school"]["full_name"], "九章修改测试甲学校（新）")
        self.assertEqual(body["school"]["short_name"], "修改甲新")
        self.assertTrue(body.get("ai_log"), "修改学校必须留审计日志")
        after = self._engine_row(code)
        self.assertEqual(after["name"], "九章修改测试甲学校（新）")
        self.assertEqual(after["short_name"], "修改甲新")
        self.assertNotEqual(after["initials"], before["initials"], "全称改了拼音要跟着重算")
        self.assertEqual(after["region"], before["region"], "没传地区时保留原地区")
        self.assertEqual(after["region_id"], before["region_id"])
        rows = self._search("修改甲新")
        self.assertTrue(rows and rows[0]["id"] == code, rows)
        self.assertEqual(rows[0]["full_name"], "九章修改测试甲学校（新）")

    def test_02_same_name_only_blocks_other_schools(self) -> None:
        school = self._create("九章修改测试乙学校", "修改乙", "黑龙江大庆")
        code = school["id"]
        # 改回同全称 / 同简称自己的名字不算冲突。
        status, body = self._update(code, "九章修改测试乙学校", "修改乙")
        self.assertEqual(status, 200, body)
        self.assertEqual(body["school"]["id"], code)
        # 撞别人的简称：原话 409。
        other = self._create("九章修改测试乙二学校", "修改乙二", "黑龙江哈尔滨")
        status, body = self._update(code, "九章修改测试乙学校", "修改乙二")
        self.assertEqual(status, 409, body)
        self.assertEqual(body["detail"]["message"],
                         "❌ 简称冲突，已被【九章修改测试乙二学校】占用")
        self.assertEqual(body["detail"]["existing_full_name"], "九章修改测试乙二学校")
        self.assertEqual(self._engine_row(code)["short_name"], "修改乙", "冲突时一个字都不许落库")
        # 撞别人的全称：400，同名学校不重复。
        status, body = self._update(other["id"], "九章修改测试乙学校", "乙二改")
        self.assertEqual(status, 400, body)
        self.assertIn("同全称", str(body.get("detail") or ""))

    def test_03_update_region_only_when_touched(self) -> None:
        school = self._create("九章修改测试丙学校", "修改丙", "黑龙江大庆")
        code = school["id"]
        before = self._engine_row(code)
        status, body = self._update(code, "九章修改测试丙学校（改）", "修改丙")
        self.assertEqual(status, 200, body)
        self.assertEqual(self._engine_row(code)["region"], before["region"])
        status, body = self._update(code, "九章修改测试丙学校（改）", "修改丙", "黑龙江哈尔滨")
        self.assertEqual(status, 200, body)
        con = sqlite3.connect(
            [p for p in sorted((self.data_dir / "banks").glob("*.db"))
             if p.name.endswith(".v2.db")][0])
        try:
            city = con.execute(
                "SELECT id FROM dim_regions WHERE name = '哈尔滨' AND level = 2").fetchone()
        finally:
            con.close()
        self.assertIsNotNone(city)
        self.assertEqual(self._engine_row(code)["region"], "黑龙江哈尔滨")
        self.assertEqual(self._engine_row(code)["region_id"], int(city[0]))

    def test_04_update_engine_seed_school_registers_workspace_row(self) -> None:
        code = HAERBIN["code"]
        status, body = self._update(code, "哈尔滨市第三中学校（改）", "哈三中改")
        self.assertEqual(status, 200, body)
        self.assertEqual(body["school"]["id"], code)
        rows = self._search("哈三中改")
        self.assertTrue(rows and rows[0]["id"] == code, rows)
        self.assertEqual(rows[0]["source"], "workspace")
        row = self._engine_row(code)
        self.assertEqual(row["name"], "哈尔滨市第三中学校（改）")
        self.assertEqual(row["short_name"], "哈三中改")

    def test_05_invalid_or_missing_id_is_rejected(self) -> None:
        status, body = self._request("/api/meta/schools/update", "POST",
                                     {"id": "bad-id", "full_name": "九章坏编号学校"})
        self.assertEqual(status, 400, body)
        status, body = self._request("/api/meta/schools/update", "POST",
                                     {"id": "sch_notexist0000", "full_name": "九章查无此校"})
        self.assertEqual(status, 400, body)
        self.assertIn("没有这所学校", str(body.get("detail") or ""))


class SchoolUpdateWiringTest(unittest.TestCase):
    """按钮 / 前端调用 / 宿主中继三处接线必须对齐，防止再出现「分支写了白名单漏了」。"""

    def test_01_editor_has_edit_button_and_calls_update(self) -> None:
        dist = ROOT.parent / "jiuzhang-plugins" / "src" / "org.jiuzhang.editor" / "dist"
        html = (dist / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="epBodySchoolEdit"', html)
        self.assertIn("修改学校", html)
        self.assertNotIn('id="epBodySchoolChange"', html, "「换一所学校」按钮已删除")
        self.assertNotIn("换一所学校", html, "「换一所学校」文案已删除")
        dialog = (dist / "ui_meta_school_create.js").read_text(encoding="utf-8")
        self.assertIn('hostCall("meta.school_update"', dialog)
        self.assertIn('titleEl.textContent = editing ? "修改学校" : "新建学校"', dialog)
        school = (dist / "ui_meta_school.js").read_text(encoding="utf-8")
        self.assertIn('getElementById("epBodySchoolEdit")', school)
        self.assertNotIn('epBodySchoolChange', school, "ui_meta_school.js 不再引用已删除按钮")

    def test_02_host_whitelist_and_relay_branch(self) -> None:
        command = (ROOT / "static" / "js" / "stage_command.js").read_text(encoding="utf-8")
        relay = (ROOT / "static" / "js" / "stage_relay_io.js").read_text(encoding="utf-8")
        self.assertIn('"meta.school_update"', command)
        self.assertIn('method === "meta.school_update"', relay)
        self.assertIn('withWriteToken("/api/meta/schools/update"', relay)


if __name__ == "__main__":
    unittest.main()
