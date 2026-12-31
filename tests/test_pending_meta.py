"""批次公共元数据与拖入文件的分拣契约：``/api/pending/*/meta`` 与 ``/api/ingest/files``。

运行：``.venv/Scripts/python.exe -m unittest tests.test_pending_meta``

钉住十二条口径：
- 卷名由老师手定（display_name，默认原文件名，可改），不再按元数据自动拼；
- 改一次公共字段，这一批**池子里**的所有题立刻同步 ``sources``；
- 明细学校拆成隐藏标签（井号开头），老师的可见标签一个都不许挤掉；
- 主体 → 明细名单记在历史里，下次填同一主体自动带出；
- **搜「哈三中」要能搜出「三省六校」那道题**；
- 拖进来的文件按后缀分拣，``.zip`` 静默忽略（不提示、不建批次）；
- 文本类走轻量解析，解析不出题就如实说，不许编；
- 年份不是数字、批次不存在，一律拒；
- 同一批里的题按**录入先后**排，审核台看到的次序就是卷面次序；
- 老库（结构 v3）升上来时次序原样保留，不在老师脚下重排；
- 入库是**两段式**：响应先把批次立起来，识别在后台跑，占位题**就地**换成真题；
- 年级跟着批次走：一次填，整批的契约根字段 ``grade`` 与主库 ``sources.grade`` 都跟着改；
  批次空着时不许抹平老师逐题手写的年级。
- 认不出内容就如实留一条「待识别」，不许编题。
"""

from __future__ import annotations

import sys as _sys
from pathlib import Path as _path

_sys.path.insert(0, str(_path(__file__).resolve().parents[1]))

from app.core import wire  # noqa: E402

import base64
import copy
import os
import shutil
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
from tests import bank_v2_support  # noqa: E402
TOKEN = "pending-meta-contract-token"
PLUGIN_ID = "org.jiuzhang.bank-engine"

EXAM_ZH_MD = """# 2024 三省六校 联考（节选）

\\begin{question}
已知 $f(x)=x^2-2x+3$，求 $f(x)$ 的最小值。
\\begin{choices}
\\item $1$
\\item $2$
\\item $3$
\\item $4$
\\end{choices}
\\end{question}
\\begin{solution}
答案：A

由配方得 $f(x)=(x-1)^2+2$，当 $x=1$ 时取最小值 $2$。
\\end{solution}
"""


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _question(index: int = 1, stem: str = "", tags: list | None = None) -> dict:
    """一道合契约的选择题（契约 3.0 难度 L1–L5）。"""
    text = stem or f"第 {index} 题：已知 $x^2 + {index} = 0$，求 $x$ 的值（$x>0$）。"
    document = {
        "type": "single_choice",
        "stem": text,
        "difficulty": "L2",
        "options": [
            {"key": "A", "content": "$1$"},
            {"key": "B", "content": "$2$"},
            {"key": "C", "content": "$3$"},
            {"key": "D", "content": "$4$"},
        ],
        "answer": {"kind": "choice", "choice_keys": ["A"], "final": "A"},
        "solution": "由 $x^2+1=0$ 得 $x=\\pm i$，取正根。",
    }
    if tags:
        document["tags"] = list(tags)
    return document


class PendingMetaContractTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = tempfile.TemporaryDirectory()
        cls.tmp_root = Path(cls.tmp.name)
        cls.data_dir = cls.tmp_root / "data"
        cls.plugins_dir = cls.tmp_root / "plugins"
        cls.data_dir.mkdir(parents=True, exist_ok=True)
        bank_v2_support.prepare_plugins_dir(cls.plugins_dir)
        cls._seed_v3_pool()
        cls.port = _free_port()
        env = os.environ.copy()
        env["JZO_DATA_DIR"] = str(cls.data_dir)
        env["JZO_PLUGINS_DIR"] = str(cls.plugins_dir)
        env["JZO_LOCAL_TOKEN"] = TOKEN
        # 本模块测的是批次公共元数据与学校字典这条链，用例前提之一是「导入的题仍留在
        # 这一批里」。判据 3.5 的自动抽走会把判成重题的那几行搬进重题池，与它直接冲突，
        # 故这台测试服务关掉自动抽走（抽走本身由 tests/test_pending_pool.py 覆盖）。
        env["JZO_POOL_ADMIT_DISABLED"] = "1"
        # AI 一律走 Mock：这些测试不许真联网，也不许读老师本机的密钥。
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
        deadline = time.time() + 20
        try:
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
            raise RuntimeError("服务未在 20 秒内就绪")
        except BaseException:
            # P1④：``setUpClass`` 抛异常时 unittest 不会跑 ``tearDownClass``，
            # 这座服务会一直攥着临时目录的句柄。就绪段失败就地收干净再原样抛。
            cls._stop_process()
            cls.tmp.cleanup()
            raise

    @classmethod
    def _stop_process(cls) -> None:
        cls.process.terminate()
        try:
            cls.process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            cls.process.kill()
            try:
                cls.process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                pass

    @classmethod
    def tearDownClass(cls) -> None:
        cls._stop_process()
        cls.tmp.cleanup()

    # ---------- 老库（结构 v3）预置 ----------

    V3_POOL_IDS = ("p_zzz111", "p_aaa222", "p_mmm333")

    @classmethod
    def _seed_v3_pool(cls) -> None:
        """服务起来之前先摆一个结构 v3 的中转站：三道题同一时刻入池。

        题号故意与入池先后对不上（入池是 zzz/aaa/mmm，旧口径按号排就是 aaa/mmm/zzz），
        这样「升级后次序原样保留」和「升级后按号重排」两件事才分得开。
        """
        path = cls.data_dir / "pending.db"
        con = sqlite3.connect(path)
        try:
            con.executescript(
                """
                CREATE TABLE IF NOT EXISTS batches (
                    batch_id      TEXT PRIMARY KEY,
                    label         TEXT NOT NULL,
                    created_at    TEXT NOT NULL,
                    updated_at    TEXT NOT NULL,
                    source_backup TEXT NOT NULL DEFAULT '',
                    source_name   TEXT NOT NULL DEFAULT '',
                    meta_json     TEXT NOT NULL DEFAULT '{}',
                    approved_json TEXT NOT NULL DEFAULT '[]',
                    total         INTEGER NOT NULL DEFAULT 0,
                    pending_count INTEGER NOT NULL DEFAULT 0,
                    assets_json   TEXT NOT NULL DEFAULT '[]'
                );
                CREATE TABLE IF NOT EXISTS pending_questions (
                    id          TEXT PRIMARY KEY,
                    batch_id    TEXT NOT NULL,
                    doc_json    TEXT NOT NULL,
                    assets_json TEXT NOT NULL,
                    origin      TEXT NOT NULL DEFAULT '',
                    created_at  TEXT NOT NULL,
                    updated_at  TEXT NOT NULL
                );
                """
            )
            con.execute(
                "INSERT INTO batches (batch_id, label, created_at, updated_at, total,"
                " pending_count, assets_json) VALUES (?, ?, ?, ?, ?, ?, ?)",
                ("B-001", "老批次", "2026-01-01T00:00:00+08:00",
                 "2026-01-01T00:00:00+08:00", 3, 3, "[]"),
            )
            for pending_id in cls.V3_POOL_IDS:
                con.execute(
                    "INSERT INTO pending_questions (id, batch_id, doc_json, assets_json,"
                    " origin, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (pending_id, "B-001", wire.dumps(_question(1), ensure_ascii=False),
                     "[]", "old.pool", "2026-01-01T00:00:00+08:00",
                     "2026-01-01T00:00:00+08:00"),
                )
            con.execute("PRAGMA user_version = 3")
            con.commit()
        finally:
            con.close()

    # ---------- HTTP 小工具 ----------

    def _request(self, path: str, method: str = "GET", body: dict | None = None,
                 token: str | None = TOKEN) -> tuple[int, object]:
        data = wire.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
        request = urllib.request.Request(self.base + path, data=data, method=method)
        request.add_header("Accept", "application/json")
        if data is not None:
            request.add_header("Content-Type", "application/json")
        if token:
            request.add_header("X-JZO-Token", token)
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                raw = response.read()
                return response.status, (wire.loads(raw.decode("utf-8")) if raw else None)
        except urllib.error.HTTPError as error:
            try:
                raw = error.read()
                return error.code, (wire.loads(raw.decode("utf-8")) if raw else None)
            finally:
                error.close()

    def _save(self, questions: list, **kwargs) -> tuple[int, object]:
        body = {"questions": questions}
        body.update(kwargs)
        return self._request("/api/pending/batches", "POST", body)

    def _set_meta(self, batch_id: str, meta: dict) -> tuple[int, object]:
        return self._request(f"/api/pending/batches/{batch_id}/meta", "PATCH", meta)

    def _batch_items(self, batch_id: str) -> list[dict]:
        status, body = self._request(f"/api/pending/batches/{batch_id}/questions")
        self.assertEqual(status, 200, body)
        return body["items"]

    def _wait_parsed(self, batch_id: str, needle: str, timeout: float = 30.0) -> list[dict]:
        """等后台解析把占位题换成真题。

        入库是两段式：响应先把批次立起来，识别在后台任务里跑完再就地替换占位题。
        所以「解析完了没有」只能轮询，不许假设响应回来时就已经解析完。
        """
        deadline = time.time() + timeout
        items: list[dict] = []
        while time.time() < deadline:
            items = self._batch_items(batch_id)
            for item in items:
                if needle in str(item["question"].get("stem") or ""):
                    return items
            time.sleep(0.2)
        self.fail(f"等了 {timeout}s，批次 {batch_id} 里还是没解析出含「{needle}」的题："
                  f"{[item['question'].get('stem') for item in items]}")
        return items

    # ---------- 判据 ----------

    def test_01_the_display_name_is_what_the_teacher_sets(self) -> None:
        status, body = self._save([{"question": _question(201)}])
        self.assertEqual(status, 201, body)
        batch_id = body["batch_id"]
        status, result = self._set_meta(batch_id, {
            "year": 2024,
            "region": "黑吉辽",
            "body": "三省六校",
            "exam_type": "高三联考",
            "subject": "数学",
            "schools": ["哈三中"],
            "display_name": "2024年三省六校高三联考数学",
        })
        self.assertEqual(status, 200, result)
        self.assertEqual(result["meta"]["display_name"], "2024年三省六校高三联考数学")
        self.assertNotIn("standard_name", result["meta"],
                         "标准名已下线，批次 meta 里只留 display_name / source_name")

    def test_02_the_retired_standard_name_cannot_override_display_name(self) -> None:
        status, body = self._save([{"question": _question(211)}])
        self.assertEqual(status, 201, body)
        status, result = self._set_meta(body["batch_id"], {
            "year": 2023,
            "region": "黑龙江",
            "body": "哈三中",
            "exam_type": "一模",
            "subject": "数学",
            "display_name": "老师定的卷名",
            "name_mode": "manual",
            "standard_name": "我手改的标准名",
        })
        self.assertEqual(status, 200, result)
        self.assertEqual(result["meta"]["display_name"], "老师定的卷名",
                         "正式卷名只认 display_name，旧 standard_name 一律作废")
        self.assertNotIn("standard_name", result["meta"])
        self.assertNotIn("name_mode", result["meta"])

    def test_03_every_question_in_the_batch_gets_the_sources(self) -> None:
        status, body = self._save([{"question": _question(221)}, {"question": _question(222)}])
        self.assertEqual(status, 201, body)
        batch_id = body["batch_id"]
        status, result = self._set_meta(batch_id, {
            "year": 2024,
            "region": "黑吉辽",
            "body": "三省六校",
            "exam_type": "高三联考",
            "subject": "数学",
            "display_name": "2024年三省六校高三联考数学",
        })
        self.assertEqual(status, 200, result)
        self.assertEqual(result["synced"], 2, "这一批的两道题都要同步")
        for item in self._batch_items(batch_id):
            source = item["question"]["source"]
            self.assertEqual(source["year"], 2024)
            self.assertEqual(source["region"], "黑吉辽")
            self.assertEqual(source["body"], "三省六校")
            self.assertEqual(source["exam_type"], "高三联考")
            self.assertEqual(source["paper_title"], "2024年三省六校高三联考数学",
                             "卷名落 source.paper_title，题库写库时就是 exams.name")

    def test_04_exam_body_keeps_only_one_school(self) -> None:
        """考试主体只许一所学校：多送的名单只认第一所，题目文档只落字典 ID。

        2026-12-05 用户拍板：多校明细下线（界面上没有「再加一所」的入口），
        school_ids 长度恒 ≤ 1；第二所及以后的学校一个字节都不许落进文档。
        """
        status, body = self._save([{"question": _question(231, tags=["联考"])}])
        self.assertEqual(status, 201, body)
        batch_id = body["batch_id"]
        status, result = self._set_meta(batch_id, {
            "body": "三省六校",
            "schools": ["哈三中", "哈师大附中"],
        })
        self.assertEqual(status, 200, result)
        self.assertEqual(len(result["meta"]["school_ids"]), 1, "回执里也只许剩一所学校")
        item = self._batch_items(batch_id)[0]
        source = item["question"]["source"]
        self.assertEqual(len(source["school_ids"]), 1, "单校约束：school_ids 长度不超过 1")
        self.assertEqual(source["school_id"], source["school_ids"][0])
        self.assertRegex(source["school_ids"][0], r"^sch_[A-Za-z0-9_-]{4,40}$")
        self.assertIn("联考", item["question"]["tags"], "可见标签一个都不许被挤掉")
        self.assertFalse([tag for tag in item["question"]["tags"] if tag.startswith("#")],
                         "校名不再拆成隐藏标签")
        document = wire.dumps(item["question"], ensure_ascii=False)
        self.assertNotIn("哈师大附中", document, "第二所学校一个字节都不许进文档")
        self.assertFalse(bool(source.get("schools")), "明细名单整块下线，source 里不再有这一格")
        self.assertEqual([s["short_name"] for s in result["meta"]["school_details"]],
                         ["哈三中"])

    def test_05_history_remembers_body_and_school_group(self) -> None:
        status, body = self._save([{"question": _question(241)}])
        self.assertEqual(status, 201, body)
        status, _ = self._set_meta(body["batch_id"], {
            "region": "黑吉辽",
            "body": "三省六校",
            "exam_type": "高三联考",
            "subject": "数学",
            "schools": ["哈三中", "哈师大附中"],
        })
        self.assertEqual(status, 200)
        status, history = self._request("/api/pending/meta/history")
        self.assertEqual(status, 200, history)
        self.assertIn("三省六校", history["history"]["body"])
        self.assertIn("黑吉辽", history["history"]["region"])
        self.assertNotIn("subject", history["history"], "学科已退出批次公共元数据历史")
        self.assertEqual(history["groups"].get("三省六校"), ["哈三中"],
                         "单校之后，主体 → 学校这份对应只剩一所")

    def test_06_search_by_school_finds_the_group_question(self) -> None:
        """搜「哈三中」要能搜出「三省六校」那道题——明细学校是隐藏标签。"""
        stem = "三省六校那道题：已知 $g(x)=\\ln x$，求 $g'(1)$ 的值（　　）。"
        status, body = self._save([{"question": _question(251, stem=stem)}])
        self.assertEqual(status, 201, body)
        batch_id = body["batch_id"]
        status, _ = self._set_meta(batch_id, {
            "year": 2024, "region": "黑吉辽", "body": "三省六校",
            "exam_type": "高三联考", "subject": "数学", "schools": ["哈三中"],
        })
        self.assertEqual(status, 200)
        pending_id = self._batch_items(batch_id)[0]["id"]
        status, approved = self._request(
            f"/api/pending/items/{pending_id}/approve", "POST", {})
        self.assertEqual(status, 200, approved)
        question_id = approved["question_id"]

        status, found = self._request(
            f"/api/bank/plugins/{PLUGIN_ID}/questions?q=" + urllib.parse.quote("哈三中"))
        self.assertEqual(status, 200, found)
        ids = [item["id"] for item in found["items"]]
        self.assertIn(question_id, ids, "搜「哈三中」要能搜出「三省六校」那道题")
        self.assertGreaterEqual(found["total"], 1)

    def test_07_text_file_becomes_a_batch(self) -> None:
        payload = "data:text/markdown;base64," + base64.b64encode(
            EXAM_ZH_MD.encode("utf-8")).decode("ascii")
        status, body = self._request("/api/ingest/files", "POST", {
            "files": [{"name": "2024三省六校.md", "data_url": payload}],
        })
        self.assertEqual(status, 201, body)
        self.assertTrue(body["batch_id"], "文本类走轻量解析，要建出批次")
        self.assertTrue(body["saved_ids"], "批次里先要有一条款")
        self.assertEqual(body["kinds"], ["text"])
        items = self._wait_parsed(body["batch_id"], "f(x)")
        self.assertIn("f(x)", items[0]["question"]["stem"])
        card = None
        status, listing = self._request("/api/pending/batches")
        for entry in listing["batches"]:
            if entry["batch_id"] == body["batch_id"]:
                card = entry
        self.assertIsNotNone(card)
        # 2026-12-05 用户拍板：列表卡片读的 source_name 列建批次时就写**去后缀**的卷名，
        # 原文件名（带 .md）留在 meta.source_name 做底档——列表首行从此不挂文件后缀。
        self.assertEqual(card["source_name"], "2024三省六校",
                         "卡片列挂去后缀的卷名，.md 不占标题")
        self.assertEqual(card["meta"]["source_name"], "2024三省六校.md",
                         "原文件名要留在底档上，删掉「解析版」时才有东西可退回")

    def test_08_zip_is_ignored_silently(self) -> None:
        status, before = self._request("/api/pending/batches")
        self.assertEqual(status, 200)
        payload = "data:application/zip;base64," + base64.b64encode(b"PK\x03\x04rest").decode("ascii")
        status, body = self._request("/api/ingest/files", "POST", {
            "files": [{"name": "插件包.zip", "data_url": payload}],
        })
        self.assertEqual(status, 201, body)
        self.assertEqual(body["batch_id"], "", ".zip 静默忽略：不建批次")
        self.assertEqual(body["saved_ids"], [])
        self.assertEqual(body["ignored"], ["插件包.zip"])
        status, after = self._request("/api/pending/batches")
        self.assertEqual(len(after["batches"]), len(before["batches"]),
                         ".zip 不许凭空多出一个批次")

    def test_09_bad_meta_is_rejected(self) -> None:
        status, body = self._save([{"question": _question(261)}])
        self.assertEqual(status, 201, body)
        batch_id = body["batch_id"]
        status, _ = self._set_meta(batch_id, {"year": "二四"})
        self.assertEqual(status, 400, "年份只能填数字")
        status, _ = self._set_meta(batch_id, {"year": 1200})
        self.assertEqual(status, 400, "年份要落在 1900–2100 之间")
        status, _ = self._set_meta("B-999", {"subject": "数学"})
        self.assertEqual(status, 404, "批次不存在就 404")

    def test_10_meta_write_needs_the_write_token(self) -> None:
        status, body = self._save([{"question": _question(271)}])
        self.assertEqual(status, 201, body)
        status, _ = self._request(
            f"/api/pending/batches/{body['batch_id']}/meta", "PATCH",
            {"subject": "数学"}, token=None)
        self.assertEqual(status, 401, "改公共元数据是写操作，必须带一次性写令牌")

    def test_11_batch_questions_keep_entry_order(self) -> None:
        """一批题是一次写进去的，时间戳全一样——次序必须由次序号说了算。

        早先只能按「时间 + 随机号」排，于是同一批题在审核台里是乱的：
        老师按卷面顺序核题，屏幕上的顺序却随缘。
        """
        questions = [{"question": _question(281 + n)} for n in range(6)]
        status, body = self._save(questions)
        self.assertEqual(status, 201, body)
        items = self._batch_items(body["batch_id"])
        self.assertEqual(len(items), 6)
        stems = [str(item["question"]["stem"]) for item in items]
        expected = [str(item["question"]["stem"]) for item in questions]
        self.assertEqual(stems, expected, "同一批里的题必须按录入先后排")
        # 之后再往这一批里加题，新题排在队尾，原来的次序不动。
        status, body = self._save([{"question": _question(299)}],
                                  batch_id=body["batch_id"])
        self.assertEqual(status, 201, body)
        stems = [str(item["question"]["stem"]) for item in self._batch_items(body["batch_id"])]
        self.assertEqual(stems, expected + [str(_question(299)["stem"])])

    def test_12_old_v3_pool_upgrades_without_reshuffling(self) -> None:
        """老库升到新结构：次序原样保留，题一条不少。"""
        con = sqlite3.connect(self.data_dir / "pending.db")
        try:
            # 结构版本随「批次扫描标记」（v10）继续上走：
            # 本例判的还是老那条——升上去之后题一条不少、次序不乱。版本号写死在这里，
            # 是为了「升没升到位」一眼可见（原断言是 6，S3 之后不成立，非判据变更）。
            self.assertEqual(int(con.execute("PRAGMA user_version").fetchone()[0]), 19)
            columns = {str(row[1]) for row in con.execute("PRAGMA table_info(pending_questions)")}
            self.assertIn("seq", columns, "结构 v4 必须有次序号这一列")
            tag_columns = {str(row[1]) for row in con.execute("PRAGMA table_info(exam_types)")}
            self.assertIn("pinyin", tag_columns, "结构 v6 必须有标签拼音首字母这一列")
            tables = {str(row[0]) for row in con.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'")}
            for table in ("schools", "scene_types", "exam_types"):
                self.assertIn(table, tables, f"结构 v5 必须有 {table} 字典表")
            rows = con.execute(
                "SELECT id, seq FROM pending_questions WHERE batch_id = 'B-001'"
                " ORDER BY seq ASC").fetchall()
        finally:
            con.close()
        self.assertEqual([str(row[0]) for row in rows],
                         ["p_aaa222", "p_mmm333", "p_zzz111"],
                         "升级前的次序（按时间 + 号）要原样固化成次序号")
        self.assertEqual([int(row[1]) for row in rows], [1, 2, 3])
        items = self._batch_items("B-001")
        self.assertEqual([str(item["id"]) for item in items],
                         ["p_aaa222", "p_mmm333", "p_zzz111"],
                         "升级不许在老师脚下重排这一批题")

    def test_13_batch_appears_first_and_parsing_runs_in_background(self) -> None:
        """入库是两段式：批次先立起来，识别在后台跑，占位题就地换成真题。

        早先是一条道走到底：先把文件解析完（图片要等 OCR）才建批次。
        老师粘贴完只能对着空屏等模型转写。
        """
        payload = "data:text/markdown;base64," + base64.b64encode(
            EXAM_ZH_MD.encode("utf-8")).decode("ascii")
        # 同一个测试类共用一个工作区：本文件前面若已导入过同一份字节，文件级查重会挡下。
        # 这条用例测的是两段式解析，不是查重，按「仍要导入」放行。
        status, body = self._request("/api/ingest/files", "POST", {
            "files": [{"name": "两段式.md", "data_url": payload,
                       "meta": {"force_import": True}}],
        })
        self.assertEqual(status, 201, body)
        self.assertTrue(body["batch_id"], "响应回来时批次就该立起来了")
        self.assertEqual(body["parsing"], True, "响应里要说明识别还在后台跑")
        self.assertEqual(len(body["saved_ids"]), 1, "一个文件先留一条占位题")
        pending_id = str(body["saved_ids"][0])

        items = self._wait_parsed(body["batch_id"], "f(x)")
        self.assertEqual(len(items), 1, "占位题要被就地替换，不许多出一道重影")
        self.assertEqual(str(items[0]["id"]), pending_id,
                         "替换要占原来的号：号一变，老师手里那条就断了")
        self.assertNotIn("正在解析", str(items[0]["question"]["stem"]))
        self.assertIn("f(x)", str(items[0]["question"]["stem"]))

    def test_14_unparsable_file_keeps_an_honest_placeholder(self) -> None:
        """认不出内容就如实留一条「待识别」，不许编题，也不许把批次丢掉。"""
        payload = "data:text/markdown;base64," + base64.b64encode(
            "这只是一段没有题号的散文。".encode("utf-8")).decode("ascii")
        status, body = self._request("/api/ingest/files", "POST", {
            "files": [{"name": "散文.md", "data_url": payload}],
        })
        self.assertEqual(status, 201, body)
        self.assertTrue(body["batch_id"], "认不出也要有批次")
        items = self._wait_parsed(body["batch_id"], "待识别")
        self.assertTrue(items, "批次里至少留一条")
        stems = [str(item["question"]["stem"]) for item in items]
        self.assertTrue(any("待识别" in stem for stem in stems),
                        f"认不出就要写明「待识别」，实际是：{stems}")

    def test_14b_multi_file_upload_makes_one_batch_per_file(self) -> None:
        """拖进 N 个文件就立 N 个批次：各自独立、各自后台解析、题目不许串门。

        早先九个文件混成一锅 71 道题的大杂烩，老师在审核台里分不清哪道题
        出自哪张卷子。这里钉住：文件数组逐个建批次，批次卡片各记各的文件名。
        """
        texts = (
            "# 卷一\n\n" + EXAM_ZH_MD,
            "# 卷二\n\n\\begin{question}\n"
            "已知 $g(x)=x^3+1$，求 $g(0)$ 的值。\n"
            "\\begin{choices}\n\\item $1$\n\\item $0$\n\\end{choices}\n"
            "\\end{question}\n\\begin{solution}\n答案：A\n\\end{solution}\n",
        )
        names = ("卷一.md", "卷二.md")
        files = [
            {"name": name,
             "data_url": "data:text/markdown;base64,"
                         + base64.b64encode(text.encode("utf-8")).decode("ascii")}
            for name, text in zip(names, texts)
        ]
        status, body = self._request("/api/ingest/files", "POST", {"files": files})
        self.assertEqual(status, 201, body)
        self.assertEqual(len(body["batch_ids"]), 2, "两个文件要立两个批次")
        self.assertEqual(len(set(body["batch_ids"])), 2, "批次号不许重合")
        self.assertEqual(body["batch_id"], body["batch_ids"][0],
                         "老口径的 batch_id 指向第一个批次，插件老代码不许断")
        self.assertEqual(body["kinds"], ["text", "text"])
        self.assertEqual(len(body["saved_ids"]), 2, "每个文件先各留一条占位题")
        self.assertEqual(body["parsing"], True)

        status, listing = self._request("/api/pending/batches")
        self.assertEqual(status, 200)
        source_names = {entry["batch_id"]: entry["source_name"]
                        for entry in listing["batches"]}
        for batch_id, name in zip(body["batch_ids"], names):
            stem = name.rsplit(".", 1)[0]
            self.assertEqual(source_names.get(batch_id), stem,
                             "每个批次卡片挂自己的卷名（建批次时就去掉后缀）")

        first_items = self._wait_parsed(body["batch_ids"][0], "f(x)")
        second_items = self._wait_parsed(body["batch_ids"][1], "g(x)")
        self.assertEqual(len(first_items), 1)
        self.assertEqual(len(second_items), 1)
        first_stem = str(first_items[0]["question"]["stem"])
        second_stem = str(second_items[0]["question"]["stem"])
        self.assertIn("f(x)", first_stem)
        self.assertNotIn("g(x)", first_stem, "第二卷的题不许跑进第一批")
        self.assertIn("g(x)", second_stem)
        self.assertNotIn("f(x)", second_stem, "第一卷的题不许跑进第二批")

    # ---------- 全域数据字典（结构 v5） ----------

    def test_15_school_short_name_conflict_is_blocked_with_exact_message(self) -> None:
        status, created = self._request("/api/meta/schools", "POST", {
            "full_name": "哈尔滨师范大学附属中学", "short_name": "师大附中",
        })
        self.assertEqual(status, 201, created)
        self.assertRegex(created["school"]["id"], r"^sch_[A-Za-z0-9_-]{4,40}$")

        status, conflict = self._request("/api/meta/schools", "POST", {
            "full_name": "另一所师范大学附属中学", "short_name": "师大附中",
        })
        self.assertEqual(status, 409, conflict)
        detail = conflict["detail"]
        self.assertEqual(detail["code"], "short_name_conflict")
        self.assertEqual(detail["message"], "❌ 简称冲突，已被【哈尔滨师范大学附属中学】占用",
                         "拦截文案按主公裁定的原话，一字不改")
        self.assertEqual(detail["existing_full_name"], "哈尔滨师范大学附属中学")

    def test_16_school_dictionary_ids_flow_into_meta_and_questions(self) -> None:
        """考试主体只有一所学校：批次只存 ID，规范名由后端按 ID 现查。

        2026-12-05 机构下线后，exam_org_name 不再由面板送：后端按 school_id 反查
        学校全称写进 source.exam_org_name（题库落 dict_exam_orgs 认这一格），
        简称依旧一个字节都不进文档。
        """
        status, created = self._request("/api/meta/schools", "POST", {
            "full_name": "齐齐哈尔市实验中学", "short_name": "齐实验",
        })
        self.assertIn(status, (200, 201), created)
        school_id = str(created["school"]["id"])

        status, body = self._save([{"question": _question(301)}])
        self.assertEqual(status, 201, body)
        batch_id = body["batch_id"]
        status, result = self._set_meta(batch_id, {
            "year": 2024, "region": "黑吉辽", "body": "齐实验",
            "exam_type": "高三联考", "subject": "数学",
            "school_ids": [school_id],
        })
        self.assertEqual(status, 200, result)
        self.assertEqual(result["meta"]["school_ids"], [school_id])
        self.assertEqual(result["meta"]["school_details"][0]["short_name"], "齐实验",
                         "写只写 ID，读的时候把名字查回来给老师看")

        source = self._batch_items(batch_id)[0]["question"]["source"]
        self.assertEqual(source["school_ids"], [school_id])
        self.assertEqual(source["school_id"], school_id)
        self.assertEqual(source["exam_org_name"], "齐齐哈尔市实验中学",
                         "主体规范名只认字典里的全称，不认面板送来的字")
        self.assertNotIn("school_details", source, "展示用的学校明细不进题目文档")
        self.assertFalse(bool(source.get("schools")), "明细名单整块下线，文档里不再有这一格")
        self.assertTrue(source["school_ids"][0].startswith("sch_"), "文档里只落字典 ID")

    def test_17_the_retired_scene_field_is_ignored(self) -> None:
        """场景字段已移除：不再提供候选接口，旧载荷带来的 scene_type 也不再落库。"""
        status, _ = self._request("/api/meta/scenes")
        self.assertEqual(status, 404, "场景候选接口已下线")

        status, saved = self._save([{"question": _question(311)}])
        self.assertEqual(status, 201, saved)
        batch_id = saved["batch_id"]
        status, result = self._set_meta(batch_id, {
            "year": 2025, "scene_type": "高考题", "subject": "数学",
            "display_name": "2025年数学",
        })
        self.assertEqual(status, 200, result)
        self.assertEqual(result["meta"]["display_name"], "2025年数学",
                         "卷名就是老师定的那一个，不再有场景那一段")
        self.assertNotIn("scene_type", result["meta"], "场景字段不再回显")
        source = self._batch_items(batch_id)[0]["question"]["source"]
        self.assertNotIn("scene_type", source, "场景字段不再写进题目文档")

        status, _ = self._set_meta(batch_id, {"scene_type": "野题"})
        self.assertEqual(status, 200, "场景字段已移除，不再做白名单校验")

    def test_18_the_retired_tag_endpoints_are_gone(self) -> None:
        """标签维度已下架：候选与记忆两个接口一并下线。"""
        status, _ = self._request("/api/meta/tags")
        self.assertEqual(status, 404, "标签候选接口已下线")
        status, _ = self._request("/api/meta/tags", "POST", {"name": "集合"})
        self.assertEqual(status, 404, "标签记忆接口已下线")

    def test_19_the_teachers_name_survives_other_metadata_changes(self) -> None:
        status, saved = self._save([{"question": _question(321)}])
        self.assertEqual(status, 201, saved)
        batch_id = saved["batch_id"]
        base = {
            "year": 2024, "region": "黑吉辽", "body": "三省六校",
            "exam_type": "高三联考", "subject": "数学",
        }
        status, auto = self._set_meta(batch_id, dict(base, display_name="老师自己起的卷名"))
        self.assertEqual(status, 200, auto)
        self.assertEqual(auto["meta"]["display_name"], "老师自己起的卷名")

        # 老师接着改别的元数据：卷名一个字都不许被重算或覆盖。
        status, resumed = self._set_meta(batch_id, dict(base, region="黑龙江"))
        self.assertEqual(status, 200, resumed)
        self.assertEqual(resumed["meta"]["display_name"], "老师自己起的卷名",
                         "改结构化字段不许顺手改卷名")
        self.assertNotIn("standard_name", resumed["meta"])
        self.assertNotIn("name_mode", resumed["meta"])

    def test_20_ai_school_suggestion_only_suggests(self) -> None:
        status, before = self._request(
            "/api/meta/schools?q=" + urllib.parse.quote("工大附中"))
        self.assertEqual(status, 200, before)
        status, body = self._request("/api/meta/schools/suggest", "POST", {
            "short_name": "师大附中", "region": "黑龙江",
        })
        self.assertEqual(status, 200, body)
        self.assertEqual(body["full_name"], "哈尔滨师范大学附属中学")
        self.assertTrue(body["mock"], "测试环境走 Mock，不许真联网")
        status, after = self._request(
            "/api/meta/schools?q=" + urllib.parse.quote("工大附中"))
        self.assertEqual(status, 200, after)
        self.assertEqual(before["schools"], after["schools"],
                         "AI 只给建议，老师确认前不许偷偷建档")

    def test_21_bank_schools_keep_dictionary_ids_after_approval(self) -> None:
        status, created = self._request("/api/meta/schools", "POST", {
            "full_name": "哈尔滨市第三中学校", "short_name": "哈三中校本部",
        })
        self.assertIn(status, (200, 201), created)
        school = created["school"]

        status, saved = self._save([{"question": _question(331)}])
        self.assertEqual(status, 201, saved)
        batch_id = saved["batch_id"]
        status, result = self._set_meta(batch_id, {
            "year": 2024, "region": "黑龙江", "body": "哈三中",
            "exam_type": "一模", "subject": "数学", "school_ids": [school["id"]],
        })
        self.assertEqual(status, 200, result)
        pending_id = self._batch_items(batch_id)[0]["id"]
        status, approved = self._request(
            f"/api/pending/items/{pending_id}/approve", "POST", {})
        self.assertEqual(status, 200, approved)

        con = sqlite3.connect(self.data_dir / "banks" / f"{PLUGIN_ID}.v2.db")
        try:
            row = con.execute(
                "SELECT id, name, short_name FROM dim_schools WHERE code = ?",
                (school["id"],),
            ).fetchone()
            links = [
                str(item[0]) for item in con.execute(
                    "SELECT ext_value FROM question_extensions"
                    " WHERE question_id = ? AND namespace LIKE '%source'"
                    " AND ext_key LIKE 'school_ids.%'",
                    (approved["question_id"],),
                )
            ]
        finally:
            con.close()
        self.assertIsNotNone(row, "入库时字典 ID 要原样登记进题库")
        self.assertEqual(row[1], "哈尔滨市第三中学校")
        self.assertEqual(row[2], "哈三中校本部")
        self.assertIn(school["id"], links, "题目来源快照要按字典 ID 关联学校")

    def test_22_resaving_a_draft_keeps_batch_meta_in_its_source(self) -> None:
        """老师改一道题的源码再存回池子：这一批的公共元数据不许被抹掉。

        插件只报它看得见的题级字段（年份、题型……），学校 ID 与卷名
        全在批次上；暂存时必须按批次重写一遍，否则一道题存一次就丢一段出处。
        """
        status, created = self._request("/api/meta/schools", "POST", {
            "full_name": "哈尔滨市第九中学校", "short_name": "哈九中",
        })
        self.assertIn(status, (200, 201), created)
        school_id = created["school"]["id"]

        status, saved = self._save([{"question": _question(341)}])
        self.assertEqual(status, 201, saved)
        batch_id = saved["batch_id"]
        status, result = self._set_meta(batch_id, {
            "year": 2024, "region": "黑龙江", "body": "哈九中",
            "exam_type": "一模", "subject": "数学",
            "school_ids": [school_id],
            "display_name": "2024年哈九中一模数学",
        })
        self.assertEqual(status, 200, result)

        item = self._batch_items(batch_id)[0]
        doc = copy.deepcopy(item["question"])
        doc["source"] = {"year": 2024, "question_no": "12"}
        status, re_saved = self._save(
            [{"pending_id": item["id"], "question": doc}], batch_id=batch_id)
        self.assertEqual(status, 201, re_saved)

        source = self._batch_items(batch_id)[0]["question"]["source"]
        self.assertEqual(source["body"], "哈九中", source)
        self.assertEqual(source["school_ids"], [school_id], source)
        self.assertEqual(source["paper_title"], "2024年哈九中一模数学",
                         "卷名要按批次重写回原卷名")

    def test_23_batch_grade_writes_the_root_field_and_the_bank(self) -> None:
        """年级回到批次公共元数据：一次填整批跟着走，入库也不丢。

        契约里 ``grade`` 是**根字段**（不在 source 里），存储层再落 ``sources.grade``；
        批次没填年级时，老师逐题手写的年级一个字都不许被抹平。
        """
        handwritten = _question(402)
        handwritten["grade"] = "高二"
        status, saved = self._save([{"question": _question(401)}, {"question": handwritten}])
        self.assertEqual(status, 201, saved)
        batch_id = saved["batch_id"]

        status, result = self._set_meta(batch_id, {
            "year": 2024, "region": "黑吉辽", "subject": "数学",
        })
        self.assertEqual(status, 200, result)
        self.assertEqual(result["meta"]["grade"], "", "这一批没填年级，批次上就是空")
        self.assertEqual(
            [str(item["question"].get("grade") or "") for item in self._batch_items(batch_id)],
            ["", "高二"], "批次没填年级时，老师手写的高二必须原样留着")

        status, result = self._set_meta(batch_id, {
            "grade": "高一", "display_name": "2024年高一数学",
        })
        self.assertEqual(status, 200, result)
        self.assertEqual(result["meta"]["grade"], "高一", "年级要留在批次上，不许静默丢弃")
        self.assertEqual(result["meta"]["display_name"], "2024年高一数学",
                         "卷名只认老师给的那一个，不再按元数据现拼")
        self.assertEqual(
            [str(item["question"].get("grade") or "") for item in self._batch_items(batch_id)],
            ["高一", "高一"], "年级是契约根字段：改批次就得整批跟着改")

        pending_id = self._batch_items(batch_id)[0]["id"]
        status, approved = self._request(
            f"/api/pending/items/{pending_id}/approve", "POST", {})
        self.assertEqual(status, 200, approved)
        question_id = approved["question_id"]
        status, stored = self._request(
            f"/api/bank/plugins/{PLUGIN_ID}/questions/{question_id}")
        self.assertEqual(status, 200, stored)
        self.assertEqual(stored["grade"], "高一", "读路径也要把年级交回契约根字段")

        con = sqlite3.connect(self.data_dir / "banks" / f"{PLUGIN_ID}.v2.db")
        try:
            row = con.execute(
                "SELECT ext_value FROM question_extensions"
                " WHERE question_id = ? AND namespace = 'org.jiuzhang.core-bank.grade'"
                " AND ext_key = 'grade'",
                (question_id,),
            ).fetchone()
        finally:
            con.close()
        self.assertIsNotNone(row, "入库的题要挂上年级扩展")
        self.assertEqual(row[0], "高一", "年级落进主库扩展，教师筛选才认得它")


    def test_30_source_name_is_persisted_from_meta_patch(self) -> None:
        status, body = self._save([{"question": _question(301)}])
        self.assertEqual(status, 201, body)
        batch_id = body["batch_id"]
        status, result = self._set_meta(batch_id, {
            "source_name": "2024 哈尔滨三中 九月月考.pdf",
        })
        self.assertEqual(status, 200, result)
        self.assertEqual(result["meta"]["source_name"], "2024 哈尔滨三中 九月月考.pdf",
                         "原文件名要留底档，扩展名一个字不动")
        self.assertEqual(result["meta"]["display_name"], "2024 哈尔滨三中 九月月考",
                         "老客户端只送原文件名时，卷名默认取它，但默认卷名要去掉扩展名")
        status, listing = self._request("/api/pending/batches")
        self.assertEqual(status, 200)
        card = next(
            entry for entry in listing["batches"] if entry["batch_id"] == batch_id
        )
        # 批次卡片那一列是「卷名标题」（service 用 display_name 覆盖），同样不带扩展名；
        # 原文件名底档仍在 meta.source_name，带后缀一个字不动。
        self.assertEqual(card["source_name"], "2024 哈尔滨三中 九月月考",
                         "批次卡片标题跟着正式卷名走，默认卷名不带扩展名")
        self.assertEqual(card["meta"]["source_name"], "2024 哈尔滨三中 九月月考.pdf",
                         "原文件名底档保留扩展名")

    # ---------- 2026-12-04：批次元数据「传 ID」的五条判据 ----------

    def _bank(self) -> sqlite3.Connection:
        con = sqlite3.connect(self.data_dir / "banks" / f"{PLUGIN_ID}.v2.db")
        con.row_factory = sqlite3.Row
        return con

    def _dict_id(self, table: str, name: str) -> int:
        con = self._bank()
        try:
            row = con.execute(
                "SELECT id FROM " + table + " WHERE name = ?", (name,)).fetchone()
        finally:
            con.close()
        self.assertIsNotNone(row, f"{table} 里没有 {name}")
        return int(row[0])

    def _exam_of(self, question_id: str) -> dict:
        """题目 → 题干 → 卷：v18 两层模型下唯一合法的取卷路径。"""
        con = self._bank()
        try:
            row = con.execute(
                "SELECT e.id, e.region_id, e.exam_level_id, e.exam_type_id, e.exam_org_id"
                " FROM questions q"
                " JOIN stems s ON s.id = q.stem_id"
                " JOIN stem_exams se ON se.stem_id = s.id"
                " JOIN exams e ON e.id = se.exam_id"
                " WHERE q.id = ? ORDER BY e.id DESC", (question_id,),
            ).fetchone()
        finally:
            con.close()
        self.assertIsNotNone(row, f"题目 {question_id} 没有挂上任何卷")
        return dict(row)

    def _approve_first(self, batch_id: str) -> str:
        pending_id = self._batch_items(batch_id)[0]["id"]
        status, approved = self._request(
            f"/api/pending/items/{pending_id}/approve", "POST", {})
        self.assertEqual(status, 200, approved)
        return str(approved["question_id"])

    def test_31_region_id_from_the_dictionary_lands_in_exams_region_id(self) -> None:
        """参考地区传的是字典 ID：大庆=71 / 黑龙江=65 / 全国=369，各自落到 exams.region_id。"""
        cases = [
            ("大庆", 71, 2024),
            ("黑龙江", 65, 2025),
            ("全国", 369, 2026),
        ]
        seen: list[tuple[str, int, int]] = []
        for index, (region, region_id, year) in enumerate(cases):
            status, body = self._save([{"question": _question(510 + index)}])
            self.assertEqual(status, 201, body)
            status, result = self._set_meta(body["batch_id"], {
                "year": year, "region": region, "region_id": region_id,
                "exam_type": "模拟考", "exam_level": "省内统考", "subject": "数学",
            })
            self.assertEqual(status, 200, result)
            self.assertEqual(result["meta"]["region_id"], region_id,
                             "批次 meta 要原样记住字典 ID")
            self.assertEqual(result["synced"], 1,
                             f"这一批的题必须同步上（{result['warnings']}）")
            item = self._batch_items(body["batch_id"])[0]["question"]
            self.assertEqual(item["source"]["region"], region)
            extension = item["extensions"]["org.jiuzhang.editor"]
            self.assertEqual(extension["region_id"], region_id,
                             "题目文档要走 extensions 把字典 ID 带进主库")
            question_id = self._approve_first(body["batch_id"])
            exam = self._exam_of(question_id)
            seen.append((region, region_id, int(exam["region_id"] or 0)))
        self.assertEqual([item[2] for item in seen], [71, 65, 369],
                         f"三次真实写库的 region_id 对不上：{seen}")

    def test_32_bad_dictionary_ids_are_rejected_instead_of_guessed(self) -> None:
        """ID 只收正整数：写「黑龙江」这种名字进 ID 位一律 400，绝不猜。"""
        status, body = self._save([{"question": _question(520)}])
        self.assertEqual(status, 201, body)
        status, bad = self._set_meta(body["batch_id"], {"region_id": "黑龙江"})
        self.assertEqual(status, 400, bad)
        status, bad = self._set_meta(body["batch_id"], {"region_id": -3})
        self.assertEqual(status, 400, bad)
        status, bad = self._set_meta(body["batch_id"], {"school_id": "237"})
        self.assertEqual(status, 400, f"学校位只认字典号 sch_，整数主键不许混进来：{bad}")

    def test_33_exam_type_is_deduplicated_by_normalization(self) -> None:
        """「模拟考试」「 模拟考 」都归一成「模拟考」，dict_exam_types 不许长重复行。"""
        type_id = self._dict_id("dict_exam_types", "模拟考")
        con = self._bank()
        try:
            before = int(con.execute("SELECT COUNT(*) FROM dict_exam_types").fetchone()[0])
        finally:
            con.close()

        for index, raw in enumerate(("模拟考试", " 模拟考 ")):
            status, body = self._save([{"question": _question(530 + index)}])
            self.assertEqual(status, 201, body)
            status, result = self._set_meta(body["batch_id"], {
                "year": 2024 + index, "region": "大庆", "region_id": 71,
                "exam_type": raw, "exam_level": "省内统考", "subject": "数学",
            })
            self.assertEqual(status, 200, result)
            question_id = self._approve_first(body["batch_id"])
            exam = self._exam_of(question_id)
            self.assertEqual(int(exam["exam_type_id"]), type_id,
                             f"「{raw}」必须归一到字典里的「模拟考」")

        con = self._bank()
        try:
            after = int(con.execute("SELECT COUNT(*) FROM dict_exam_types").fetchone()[0])
            names = [str(row[0]) for row in con.execute(
                "SELECT name FROM dict_exam_types WHERE name LIKE '%模拟%'")]
        finally:
            con.close()
        self.assertEqual(after, before, f"考试类型不许因换个写法就长新行：{before} → {after}")
        self.assertEqual(names, ["模拟考"], names)

    def test_34_exam_level_id_is_carried_and_type_id_lands(self) -> None:
        """层级是必填的 7 条字典行：ID 记在批次上、名字进文档，类型落 exam_type_id。"""
        level_id = self._dict_id("dict_exam_levels", "省内统考")
        status, body = self._save([{"question": _question(540)}])
        self.assertEqual(status, 201, body)
        status, result = self._set_meta(body["batch_id"], {
            "year": 2024, "region": "大庆", "region_id": 71,
            "exam_type": "模拟考", "exam_level": "省内统考", "exam_level_id": level_id,
            "subject": "数学",
        })
        self.assertEqual(status, 200, result)
        self.assertEqual(result["meta"]["exam_level_id"], level_id,
                         "前端选的层级 ID 要原样记在批次上")
        self.assertEqual(result["synced"], 1, f"层级不能把整批同步打断：{result['warnings']}")
        item = self._batch_items(body["batch_id"])[0]["question"]
        extension = item["extensions"]["org.jiuzhang.editor"]
        self.assertEqual(extension["exam_level"], "省内统考")
        self.assertEqual(extension["exam_level_id"], level_id)
        self.assertNotIn("exam_level", item["source"],
                         "契约的 source 没有 exam_level 这一格，写进去整批题都会不同步")
        question_id = self._approve_first(body["batch_id"])
        exam = self._exam_of(question_id)
        self.assertEqual(int(exam["exam_type_id"]), self._dict_id("dict_exam_types", "模拟考"))

    def test_35_a_school_body_links_exam_org_and_school_map(self) -> None:
        """主体选的是学校：dict_exam_orgs 回挂 school_id，exam_school_map 补一行。"""
        status, created = self._request("/api/meta/schools", "POST", {
            "full_name": "大庆实验中学", "short_name": "大庆实验",
        })
        self.assertIn(status, (200, 201), created)
        school_id = str(created["school"]["id"])

        status, saved = self._save([{"question": _question(550)}])
        self.assertEqual(status, 201, saved)
        status, result = self._set_meta(saved["batch_id"], {
            "year": 2027, "region": "大庆", "region_id": 71,
            "body": "大庆实验", "exam_org_name": "大庆实验中学",
            "school_id": school_id, "school_ids": [school_id],
            "exam_type": "模拟考", "exam_level": "学校统考", "subject": "数学",
        })
        self.assertEqual(status, 200, result)
        self.assertEqual(result["synced"], 1, result["warnings"])
        question_id = self._approve_first(saved["batch_id"])
        exam = self._exam_of(question_id)

        con = self._bank()
        try:
            org = con.execute(
                "SELECT id, name, org_type, school_id FROM dict_exam_orgs WHERE id = ?",
                (exam["exam_org_id"],)).fetchone()
            school = con.execute(
                "SELECT id, name, short_name FROM dim_schools WHERE code = ?",
                (school_id,)).fetchone()
            mapped = [int(row[0]) for row in con.execute(
                "SELECT school_id FROM exam_school_map WHERE exam_id = ?", (exam["id"],))]
        finally:
            con.close()
        self.assertIsNotNone(org, "主体没有落成 dict_exam_orgs 的一行")
        self.assertEqual(str(org["name"]), "大庆实验中学")
        self.assertEqual(str(org["org_type"]), "学校", "回挂上学校的行必须认成学校类主体")
        self.assertIsNotNone(school, "字典学校要登记进 dim_schools")
        self.assertEqual(int(org["school_id"]), int(school["id"]),
                         "dict_exam_orgs.school_id 要指向这一所学校")
        self.assertEqual(mapped, [int(school["id"])],
                         "exam_school_map 要按主体学校补一行，卷子才按学校搜得到")

    def test_36_a_legacy_draft_without_ids_still_saves_by_name(self) -> None:
        """老草稿只带名字（没有 ID）：走回退匹配，照样存得下、照样落对列。"""
        status, saved = self._save([{"question": _question(560)}])
        self.assertEqual(status, 201, saved)
        status, result = self._set_meta(saved["batch_id"], {
            "year": 2028, "region": "黑龙江", "body": "三省六校",
            "exam_type": "一模", "exam_level": "省内统考", "subject": "数学",
        })
        self.assertEqual(status, 200, result)
        self.assertIsNone(result["meta"]["region_id"], "没带 ID 就是空，不许瞎猜一个")
        self.assertEqual(result["synced"], 1, result["warnings"])
        question_id = self._approve_first(saved["batch_id"])
        exam = self._exam_of(question_id)
        self.assertEqual(int(exam["region_id"]), 65, "名字回退：黑龙江必须认成 65")

    def test_37_the_edited_name_lands_in_exams_name_and_search(self) -> None:
        """真机路径：改名 → 保存 → exams.name 与列表/搜索都认这一个名字。"""
        status, saved = self._save([{"question": _question(570)}])
        self.assertEqual(status, 201, saved)
        batch_id = saved["batch_id"]
        edited = "2024年高一上学期月考数学（改名验证）"
        status, result = self._set_meta(batch_id, {
            "year": 2024, "region": "黑龙江", "region_id": 65,
            "grade": "高一", "exam_type": "月考", "exam_level": "省内统考",
            "subject": "数学", "display_name": edited,
        })
        self.assertEqual(status, 200, result)
        self.assertEqual(result["meta"]["display_name"], edited)
        question_id = self._approve_first(batch_id)

        con = self._bank()
        try:
            row = con.execute(
                "SELECT e.name FROM questions q"
                " JOIN stems s ON s.id = q.stem_id"
                " JOIN stem_exams se ON se.stem_id = s.id"
                " JOIN exams e ON e.id = se.exam_id"
                " WHERE q.id = ? ORDER BY e.id DESC", (question_id,),
            ).fetchone()
        finally:
            con.close()
        self.assertIsNotNone(row, "题目没有挂上卷")
        self.assertEqual(str(row["name"]), edited,
                         "exams.name 必须等于老师编辑后的卷名")

        status, stored = self._request(
            f"/api/bank/plugins/{PLUGIN_ID}/questions/{question_id}")
        self.assertEqual(status, 200, stored)
        self.assertEqual(stored["source"]["paper_title"], edited,
                         "读回的来源卷名也必须是改名后的那一个")

        status, found = self._request(
            f"/api/bank/plugins/{PLUGIN_ID}/questions?q="
            + urllib.parse.quote("月考数学（改名验证）"))
        self.assertEqual(status, 200, found)
        self.assertIn(question_id, [item["id"] for item in found["items"]],
                      "按编辑后的卷名搜索要能搜到这道题")

    def test_38_drag_in_then_trim_the_filename_tail(self) -> None:
        """真机口径：拖入「…解析版.md」→ 卡片显示原名 → 删掉「解析版」→ 存库。"""
        original = "2024三省六校月考数学解析版.md"
        payload = "data:text/markdown;base64," + base64.b64encode(
            EXAM_ZH_MD.encode("utf-8")).decode("ascii")
        # 与 test_13 同理：同类共用工作区，这条用例只验卷名裁剪，按「仍要导入」放行。
        status, body = self._request("/api/ingest/files", "POST", {
            "files": [{"name": original, "data_url": payload,
                       "meta": {"force_import": True}}],
        })
        self.assertEqual(status, 201, body)
        batch_id = body["batch_id"]
        self.assertTrue(batch_id, "文本类要建出批次")
        self._wait_parsed(batch_id, "f(x)")

        status, listing = self._request("/api/pending/batches")
        self.assertEqual(status, 200)
        card = next(item for item in listing["batches"] if item["batch_id"] == batch_id)
        self.assertEqual(card["source_name"], original.rsplit(".", 1)[0],
                         "默认卷名就是原文件名（去掉后缀那一个）")

        edited = "2024三省六校月考数学"
        status, result = self._set_meta(batch_id, {
            "year": 2024, "region": "黑龙江", "region_id": 65,
            "grade": "高一", "exam_type": "月考", "exam_level": "省内统考",
            "subject": "数学", "display_name": edited,
        })
        self.assertEqual(status, 200, result)
        self.assertEqual(result["meta"]["display_name"], edited)
        self.assertEqual(result["meta"]["source_name"], original,
                         "原文件名底档一个字都不许被改名带走")

        question_id = self._approve_first(batch_id)
        con = self._bank()
        try:
            row = con.execute(
                "SELECT e.name FROM questions q"
                " JOIN stems s ON s.id = q.stem_id"
                " JOIN stem_exams se ON se.stem_id = s.id"
                " JOIN exams e ON e.id = se.exam_id"
                " WHERE q.id = ? ORDER BY e.id DESC", (question_id,),
            ).fetchone()
        finally:
            con.close()
        self.assertIsNotNone(row)
        self.assertEqual(str(row["name"]), edited,
                         "exams.name 要落删掉「解析版」之后的名字")
        self.assertNotIn("解析版", str(row["name"]))


if __name__ == "__main__":
    unittest.main()
