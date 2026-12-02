"""题库 Host API：筛选、分页、注入、并发、题篮鉴权与配图边界。

原 v0.6.3 七表存储已退役：本测在临时目录装配 ``org.jiuzhang.bank-engine``
插件后端，按 v15 维度表造大纲，再经公共 HTTP ``/api/bank/*`` 验证旧契约。
出参仍是契约 2.1；难度 L1–L4，1.0 旧值（basic→L1…）照旧归一。

运行：``.venv/Scripts/python.exe -m unittest tests.test_bank_api``
"""

from __future__ import annotations

import sys as _sys
from pathlib import Path as _path

_sys.path.insert(0, str(_path(__file__).resolve().parents[1]))

from app.core import wire  # noqa: E402

import concurrent.futures
import os
import re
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
from app.core.plugins.contract import manifests  # noqa: E402
from app.core.config import plugin_source_root, settings  # noqa: E402
from jzo_plugin_sdk.errors import BankNotFound  # noqa: E402
from jzo_plugin_sdk.questions import validate_question as sdk_validate_question  # noqa: E402
from tests import bank_v2_support  # noqa: E402
from tests.core_sources import plugin_bundle, stage_source  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]

PLUGIN_SOURCE_DIR = plugin_source_root() or (ROOT / "plugins")
TOKEN = "bank-contract-token"
PLUGIN_ID = "org.jiuzhang.bank-engine"
GRADES = ("高一", "高二", "高三")
LEVELS = ("L1", "L2", "L3")


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _document(index: int, grade: str, difficulty: str, outline: dict | None = None) -> dict:
    kind = "single_choice" if index % 3 else "fill_blank"
    document = {
        "schema_version": "1.0",
        "id": f"q_test_{index:06d}",
        "type": kind,
        "stem": f"第 {index} 题：已知 $x^2 + {index} = 0$，求 $x$ 的值（$x>0$）。",
        "difficulty": difficulty,
        "tags": ["压测题", grade],
        "taxonomy": {"textbook": "人教A版", "chapter": "集合与常用逻辑用语"},
        "source": {"paper_title": "契约测试卷", "question_no": str(index)},
        "extensions": {"org.jiuzhang.legacy": {"grade": grade}},
        "meta": {
            "created_at": "2026-10-22T20:00:00+08:00",
            "updated_at": "2026-10-22T20:00:00+08:00",
            "revision": 1,
            "status": "published",
        },
    }
    if kind == "single_choice":
        document["options"] = [
            {"key": "A", "content": "$1$"},
            {"key": "B", "content": "$2$"},
            {"key": "C", "content": "$3$"},
            {"key": "D", "content": "$4$"},
        ]
        document["answer"] = {"kind": "choice", "choice_keys": ["A"], "final": "A"}
    else:
        document["answer"] = {"kind": "text", "content": "$x=1$", "final": "1"}
    document["solution"] = "由 $x^2+1=0$ 得 $x=\\pm i$，取正根。"
    if index == 1 and outline is not None:
        document["taxonomy"] = {
            "textbook": outline["book_name"],
            "chapter": outline["chapter_name"],
            "section": outline["section_name"],
            "topic": outline["kx_name"],
            "exam_point_ids": [outline["kx"], outline["kx2"]],
        }
    # 每 17 题造一道带灌库审核标记的题，供「待审任务」页签取数
    if index % 17 == 3:
        flag = "answer_absent" if (index // 17) % 2 == 0 else "structure_conflict"
        document["extensions"]["org.jiuzhang.core-bank.migration"] = {
            "flags": [flag], "run_at": "2026-10-23T10:00:00+08:00"
        }
    return document


def _seed_outline(db_path: Path) -> dict:
    """v15 维度表里造 册→章→节→双考点；第一题挂双考点的 taxonomy 由导入文档带入。

    副考点是刻意留的：读路径少回传一个挂载，插件「读—改—写」就会静默摘掉它，
    只有一题两挂的夹具才能把这条底线测出来。
    """
    outline = {
        "book": "tp_bo90000001",
        "chapter": "tp_ch90000002",
        "section": "tp_se90000003",
        "kx": "tp_kx90000004",
        "kx2": "tp_kx90000005",
        "book_name": "人教A版·必修第一册",
        "chapter_name": "1. 集合与常用逻辑用语",
        "section_name": "1.1 集合的概念",
        "kx_name": "集合中元素的个数",
        "kx2_name": "集合间的基本关系",
    }
    con = sqlite3.connect(db_path)
    try:
        for table in ("question_exam_map", "question_knowledge_map", "knowledge_exam_map",
                      "chapter_knowledge_map", "legacy_textbook_map", "dim_exam_points",
                      "dim_textbook_chapters", "dim_textbooks", "dim_textbook_versions"):
            con.execute("DELETE FROM " + table)
        subject_id = int(con.execute(
            "SELECT id FROM dict_subjects WHERE code = 'mathematics'"
        ).fetchone()[0])
        grade_id = con.execute(
            "SELECT id FROM dict_grades WHERE code = 'g10'"
        ).fetchone()
        con.execute(
            "INSERT INTO dim_textbook_versions (id, name, code, sort_order, publisher, subject_id)"
            " VALUES (90000000, '人教A版', 'contract_rja', -1, '人民教育出版社', ?)",
            (subject_id,),
        )
        con.execute(
            "INSERT INTO dim_textbooks (id, name, code, sort_order, publisher, subject_id,"
            " grade_id, version_id, volume_name) VALUES (90000001, ?, 'contract_rja_b1',"
            " -1, '人民教育出版社', ?, ?, 90000000, '必修第一册')",
            (outline["book_name"], subject_id, grade_id[0] if grade_id else None),
        )
        for row_id, name, code, parent in (
            (90000002, outline["chapter_name"], "contract_ch1", None),
            (90000003, outline["section_name"], "contract_se11", 90000002),
        ):
            con.execute(
                "INSERT INTO dim_textbook_chapters (id, name, code, sort_order,"
                " textbook_id, parent_id) VALUES (?, ?, ?, 0, 90000001, ?)",
                (row_id, name, code, parent),
            )
        for row_id, name, code in (
            (90000004, outline["kx_name"], outline["kx"]),
            (90000005, outline["kx2_name"], outline["kx2"]),
        ):
            con.execute(
                "INSERT INTO dim_exam_points (id, name, code, sort_order,"
                " subject_id, chapter_id) VALUES (?, ?, ?, 0, ?, 90000003)",
                (row_id, name, code, subject_id),
            )
        con.execute(
            "INSERT INTO legacy_textbook_map (legacy_id, textbook_id) VALUES (?, 90000001)",
            (outline["book"],),
        )
        con.execute(
            "INSERT INTO bank_meta (key, value) VALUES ('count', '120')"
            " ON CONFLICT(key) DO UPDATE SET value = excluded.value"
        )
        con.commit()
    finally:
        con.close()
    return outline


def _legacy_extensions(raw: str | None) -> dict:
    try:
        items = wire.loads(raw or "[]")
    except wire.JSONDecodeError:
        return {}
    result: dict = {}
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        key = str(item.get("key") or "")
        value = item.get("value")
        if key and isinstance(value, dict):
            result[key] = value
    return result


def _legacy_fixture_documents(fixture: Path) -> list[dict]:
    """旧 7 表夹具 → v15 公共导入文档；topic_notes 在 v15 已无对应存储。"""
    con = sqlite3.connect(fixture)
    con.row_factory = sqlite3.Row
    try:
        questions = con.execute("SELECT * FROM questions ORDER BY id").fetchall()
        topics = {
            str(row["id"]): row for row in con.execute("SELECT * FROM topics")
        }
        topic_by_question: dict[str, list[str]] = {}
        for row in con.execute("SELECT * FROM question_topics ORDER BY sort_order"):
            topic_by_question.setdefault(str(row["question_id"]), []).append(
                str(row["topic_id"])
            )
        sources = {
            str(row["id"]): row for row in con.execute("SELECT * FROM sources")
        }
        source_by_question: dict[str, sqlite3.Row] = {}
        for row in con.execute("SELECT * FROM question_sources ORDER BY id"):
            source = sources.get(str(row["source_id"]))
            if source is not None:
                source_by_question.setdefault(str(row["question_id"]), source)
    finally:
        con.close()
    children: dict[str, list[str]] = {}
    for topic_id, row in topics.items():
        parent = str(row["parent_id"] or "")
        if parent:
            children.setdefault(parent, []).append(topic_id)

    def kx_under(node_id: str) -> list[str]:
        """旧库允许题挂章/节：v15 只认考点，按子树展开；叶子节用其补挂的考点编码。"""
        result: list[str] = []
        stack = [node_id]
        while stack:
            for child in children.get(stack.pop(), []):
                if child.startswith("tp_kx"):
                    result.append(child)
                else:
                    stack.append(child)
        return result or [node_id]
    documents: list[dict] = []
    for row in questions:
        extensions = _legacy_extensions(row["extensions"])
        grade = ""
        taxonomy: dict = {}
        tags: list[str] = []
        for key, value in extensions.items():
            if key.endswith(".grade"):
                grade = str(value.get("grade") or grade)
            elif key.endswith(".taxonomy"):
                taxonomy = {**taxonomy, **value}
            elif key.endswith(".tags"):
                raw_tags = value.get("tags")
                if isinstance(raw_tags, list):
                    tags = [str(item) for item in raw_tags]
        exam_point_ids: list[str] = []
        for topic_id in topic_by_question.get(str(row["id"]), []):
            if topic_id not in topics:
                continue
            exam_point_ids.extend(
                [topic_id] if topic_id.startswith("tp_kx") else kx_under(topic_id)
            )
        exam_point_ids = list(dict.fromkeys(exam_point_ids))[:8]
        if exam_point_ids:
            taxonomy["exam_point_ids"] = exam_point_ids
        raw_options = wire.loads(row["options"] or "[]")
        options = []
        for item in raw_options if isinstance(raw_options, list) else []:
            key = str(item.get("key") or "").upper()[:1]
            content = str(item.get("content") or "")
            image_ids = [str(entry) for entry in item.get("image_ids") or []]
            if not key or not (content.strip() or image_ids):
                continue
            option: dict = {"key": key, "content": content}
            if image_ids:
                option["image_ids"] = image_ids
            options.append(option)
        kind = str(row["type"] or "fill_blank")
        raw_answer = str(row["answer"] or "").strip()
        letters = re.findall(r"[A-H]", raw_answer.upper()) if re.fullmatch(
            r"[A-Ha-h][A-Ha-h,，、]*", raw_answer
        ) else []
        if kind in ("single_choice", "multiple_choice") and letters:
            key_text = "".join(dict.fromkeys(letters))
            answer = {
                "kind": "choice", "choice_keys": list(key_text), "final": key_text,
            }
        elif kind not in ("single_choice", "multiple_choice") and raw_answer:
            answer = {"kind": "text", "content": raw_answer, "final": raw_answer}
        else:
            answer = None
        images = extensions.get("org.jiuzhang.core-bank.images", {}).get("images")
        document = {
            "schema_version": "2.1",
            "id": str(row["id"]),
            "type": kind,
            "stem": str(row["stem"] or ""),
            "difficulty": str(row["difficulty"] or ""),
            "taxonomy": taxonomy,
            "tags": tags,
            "extensions": extensions,
            "meta": {
                "created_at": str(row["created_at"] or ""),
                "updated_at": str(row["updated_at"] or ""),
                "revision": 1,
                "status": "published",
            },
        }
        if options:
            document["options"] = options
        if isinstance(images, list) and images:
            document["images"] = images
        if answer is not None:
            document["answer"] = answer
        if row["solution"]:
            document["solution"] = str(row["solution"])
        source_row = source_by_question.get(str(row["id"]))
        if source_row is not None:
            grade_value = str(source_row["grade"] or "").strip()
            if grade_value:
                document["grade"] = grade_value
            year_value = str(source_row["year"] or "").strip()
            source: dict = {
                "paper_title": str(source_row["paper_name"] or ""),
                "exam_type": str(source_row["exam_type"] or ""),
            }
            if re.fullmatch(r"(19|20)\d{2}", year_value):
                source["year"] = int(year_value)
            document["source"] = {key: value for key, value in source.items() if value}
        documents.append(document)
    return documents


def _seed_legacy_outline(db_path: Path, fixture: Path) -> None:
    """把夹具的 5 册/18 章/84 节/594 考点搬进 v15 维度表。"""
    legacy = sqlite3.connect(fixture)
    legacy.row_factory = sqlite3.Row
    try:
        rows = legacy.execute(
            "SELECT * FROM topics ORDER BY sort_order, id"
        ).fetchall()
    finally:
        legacy.close()
    con = sqlite3.connect(db_path)
    try:
        for table in ("question_exam_map", "question_knowledge_map", "knowledge_exam_map",
                      "chapter_knowledge_map", "legacy_textbook_map", "dim_exam_points",
                      "dim_textbook_chapters", "dim_textbooks", "dim_textbook_versions"):
            con.execute("DELETE FROM " + table)
        subject_id = int(con.execute(
            "SELECT id FROM dict_subjects WHERE code = 'mathematics'"
        ).fetchone()[0])
        grade_id = con.execute(
            "SELECT id FROM dict_grades WHERE code = 'g10'"
        ).fetchone()
        con.execute(
            "INSERT INTO dim_textbook_versions (id, name, code, sort_order, publisher, subject_id)"
            " VALUES (70000000, '人教A版', 'legacy_rja', 0, '人民教育出版社', ?)",
            (subject_id,),
        )
        book_map: dict[str, int] = {}
        book_order = 0
        for row in rows:
            if not str(row["id"]).startswith("tp_bo"):
                continue
            book_order += 1
            book_id = 71000000 + book_order
            book_map[str(row["id"])] = book_id
            con.execute(
                "INSERT INTO dim_textbooks (id, name, code, sort_order, publisher,"
                " subject_id, grade_id, version_id, volume_name) VALUES"
                " (?, ?, ?, ?, '人民教育出版社', ?, ?, 70000000, ?)",
                (book_id, str(row["name"]), f"legacy_book_{book_order}", book_order,
                 subject_id, grade_id[0] if grade_id else None, str(row["name"])),
            )
            con.execute(
                "INSERT INTO legacy_textbook_map (legacy_id, textbook_id) VALUES (?, ?)",
                (str(row["id"]), book_id),
            )
        chapter_map: dict[str, int] = {}
        chapter_order = 0
        for prefixes in (("tp_ch",), ("tp_se",)):
            for row in rows:
                topic_id = str(row["id"])
                if not topic_id.startswith(prefixes):
                    continue
                parent_legacy = str(row["parent_id"] or "")
                parent_book = book_map.get(parent_legacy)
                parent = None
                if parent_book is None:
                    parent = chapter_map.get(parent_legacy)
                    for book_legacy, book_id in book_map.items():
                        if str(row["path"]).startswith(book_legacy + "/"):
                            parent_book = book_id
                            break
                if parent_book is None:
                    continue
                chapter_order += 1
                chapter_id = 72000000 + chapter_order
                chapter_map[topic_id] = chapter_id
                con.execute(
                    "INSERT INTO dim_textbook_chapters (id, name, code, sort_order,"
                    " textbook_id, parent_id) VALUES (?, ?, ?, ?, ?, ?)",
                    (chapter_id, str(row["name"]), f"legacy_chapter_{chapter_order}",
                     int(row["sort_order"] or 0), parent_book, parent),
                )
        exam_point_order = 0
        seen_names: set[str] = set()
        parent_of = {str(row["id"]): str(row["parent_id"] or "") for row in rows}
        with_kx: set[str] = set()
        for topic_id in parent_of:
            if not topic_id.startswith("tp_kx"):
                continue
            node = parent_of[topic_id]
            while node:
                with_kx.add(node)
                node = parent_of.get(node, "")
        for row in rows:
            topic_id = str(row["id"])
            if not topic_id.startswith("tp_kx"):
                continue
            exam_point_order += 1
            name = str(row["name"])
            if name in seen_names:
                name = f"{name}·{exam_point_order}"
            seen_names.add(name)
            con.execute(
                "INSERT INTO dim_exam_points (id, name, code, sort_order,"
                " subject_id, chapter_id) VALUES (?, ?, ?, ?, ?, ?)",
                (73000000 + exam_point_order, name, topic_id,
                 int(row["sort_order"] or 0), subject_id,
                 chapter_map.get(str(row["parent_id"] or ""))),
            )
        # 旧库允许把题直接挂在没有子考点的节上：v15 题只能挂考点，给这类叶子节补一条考点。
        fallback_order = 0
        for row in rows:
            topic_id = str(row["id"])
            if topic_id not in chapter_map or topic_id in with_kx:
                continue
            fallback_order += 1
            name = str(row["name"])
            if name in seen_names:
                name = f"{name}·节{fallback_order}"
            seen_names.add(name)
            con.execute(
                "INSERT INTO dim_exam_points (id, name, code, sort_order,"
                " subject_id, chapter_id) VALUES (?, ?, ?, ?, ?, ?)",
                (74000000 + fallback_order, name, topic_id,
                 int(row["sort_order"] or 0), subject_id, chapter_map[topic_id]),
            )
        con.commit()
    finally:
        con.close()


class BankApiContractTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = tempfile.TemporaryDirectory()
        cls.tmp_root = Path(cls.tmp.name)
        cls.data_dir = cls.tmp_root / "data"
        cls.plugins_dir = cls.tmp_root / "plugins"
        cls.data_dir.mkdir(parents=True, exist_ok=True)
        cls.plugins_dir.mkdir(parents=True, exist_ok=True)
        cls._saved_data_env = os.environ.get("JZO_DATA_DIR")
        cls._saved_plugins_env = os.environ.get("JZO_PLUGINS_DIR")
        cls._saved_workspace = settings.workspace_id
        os.environ["JZO_DATA_DIR"] = str(cls.data_dir)
        os.environ["JZO_PLUGINS_DIR"] = str(cls.plugins_dir)
        settings.workspace_id = None

        sys.path.insert(0, str(ROOT))
        bank_v2_support.prepare_plugins_dir(cls.plugins_dir)
        bank_v2_support.install()
        cls.seed_path = bank_v2_support.engine_db_path()
        cls.outline = _seed_outline(cls.seed_path)

        documents = []
        for index in range(1, 121):
            grade = GRADES[(index - 1) % 3]
            difficulty = LEVELS[(index - 1) // 40 % 3]
            documents.append(_document(index, grade, difficulty, cls.outline))
        bank_v2_support.import_questions(PLUGIN_ID, documents)

        # 配图路由用的真实文件
        uploads = cls.data_dir / "uploads"
        uploads.mkdir(parents=True, exist_ok=True)
        (uploads / "probe.png").write_bytes(
            b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
            b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\x00\x01"
            b"\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
        )

        cls.port = _free_port()
        env = os.environ.copy()
        env["JZO_DATA_DIR"] = str(cls.data_dir)
        env["JZO_PLUGINS_DIR"] = str(cls.plugins_dir)
        env["JZO_LOCAL_TOKEN"] = TOKEN
        cls.process = subprocess.Popen(
            [
                sys.executable, "-m", "uvicorn", "app.main:app",
                "--host", "127.0.0.1", "--port", str(cls.port), "--log-level", "warning",
            ],
            cwd=str(ROOT),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        cls.base = f"http://127.0.0.1:{cls.port}"
        deadline = time.time() + 20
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

    @classmethod
    def tearDownClass(cls) -> None:
        cls.process.terminate()
        try:
            cls.process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            cls.process.kill()
        bank_v2_support.uninstall()
        for value, var in (
            (cls._saved_data_env, "JZO_DATA_DIR"),
            (cls._saved_plugins_env, "JZO_PLUGINS_DIR"),
        ):
            if value is None:
                os.environ.pop(var, None)
            else:
                os.environ[var] = value
        settings.workspace_id = cls._saved_workspace
        cls.tmp.cleanup()

    # ---------- HTTP 辅助 ----------
    def _request(self, path: str, method: str = "GET", body: dict | None = None,
                 token: bool = False) -> tuple[int, dict]:
        data = wire.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
        request = urllib.request.Request(self.base + path, data=data, method=method)
        request.add_header("Accept", "application/json")
        if data is not None:
            request.add_header("Content-Type", "application/json")
        if token:
            request.add_header("X-JZO-Token", TOKEN)
        try:
            with urllib.request.urlopen(request, timeout=15) as response:
                return response.status, wire.loads(response.read().decode("utf-8") or "{}")
        except urllib.error.HTTPError as error:
            try:
                payload = error.read().decode("utf-8")
            finally:
                error.close()
            try:
                parsed = wire.loads(payload or "{}")
            except wire.JSONDecodeError:
                parsed = {"raw": payload}
            return error.code, parsed

    def _query(self, **params) -> str:
        return urllib.parse.urlencode(params, encoding="utf-8")

    # ---------- 统计与筛选 ----------
    def test_stats_counts(self) -> None:
        status, data = self._request(f"/api/bank/plugins/{PLUGIN_ID}/stats")
        self.assertEqual(status, 200)
        self.assertEqual(data["total"], 120)
        grades = {item["name"]: item["count"] for item in data["grades"]}
        self.assertEqual(grades, {"高一": 40, "高二": 40, "高三": 40})
        self.assertEqual(data["meta"]["count"], 120)

    def test_topics_channel_lazy_expands(self) -> None:
        """大纲树通道：不给 parent 出册层，给 parent 出一层子节点，带子树题量。"""
        status, data = self._request(f"/api/bank/plugins/{PLUGIN_ID}/topics")
        self.assertEqual(status, 200)
        self.assertEqual([item["name"] for item in data["items"]], ["人教A版·必修第一册"])
        book = data["items"][0]
        self.assertEqual(book["layer"], "textbook")
        self.assertTrue(book["has_children"])
        self.assertEqual(book["question_count"], 1)
        self.assertEqual(book["note_count"], 0)

        status, kids = self._request(
            f"/api/bank/plugins/{PLUGIN_ID}/topics?" + self._query(parent_id=book["id"])
        )
        self.assertEqual(status, 200)
        self.assertEqual([item["name"] for item in kids["items"]], ["1. 集合与常用逻辑用语"])
        self.assertEqual(kids["items"][0]["parent_id"], book["id"])

        status, _data = self._request(
            f"/api/bank/plugins/{PLUGIN_ID}/topics?" + self._query(parent_id="tp_zz00000000")
        )
        self.assertEqual(status, 400)

    def test_topic_notes_channel(self) -> None:
        """v15 不再承载旧 ``topic_notes`` 表：通道保留，节点可读，笔记列表为空。"""
        status, data = self._request(
            f"/api/bank/plugins/{PLUGIN_ID}/topics/{self.outline['kx']}/notes"
        )
        self.assertEqual(status, 200)
        self.assertEqual(data["topic"]["name"], "集合中元素的个数")
        self.assertEqual(data["notes"], [])
        status, _data = self._request(f"/api/bank/plugins/{PLUGIN_ID}/topics/tp_zz00000000/notes")
        self.assertEqual(status, 400)

    def test_list_and_random_by_topic_subtree(self) -> None:
        """点册/考点都要能取到挂在末级节点上的题，且出参 taxonomy 来自路径树。"""
        status, data = self._request(
            f"/api/bank/plugins/{PLUGIN_ID}/questions?" + self._query(topic=self.outline["book"])
        )
        self.assertEqual(status, 200)
        self.assertEqual(data["total"], 1)
        item = data["items"][0]
        self.assertEqual(item["id"], "q_test_000001")
        self.assertEqual(item["taxonomy"]["exam_point_ids"], [self.outline["kx"], self.outline["kx2"]],
                         "读路径必须把主考点之外的副挂载一并回传（副考点排在主考点之后）")
        self.assertEqual(item["taxonomy"]["textbook"], "人教A版·必修第一册")
        self.assertEqual(item["taxonomy"]["section"], "1.1 集合的概念")

        status, one = self._request(
            f"/api/bank/plugins/{PLUGIN_ID}/random?" + self._query(topic=self.outline["kx"])
        )
        self.assertEqual(status, 200)
        self.assertEqual(one["id"], "q_test_000001")

    # 写路径会往同一份夹具里加题，因此一律取 z_ 前缀排在只读断言之后（本文件既有约定）
    def test_z5_extensions_round_trip_keeps_reverse_domain_object(self) -> None:
        """写入端收对象态、库里存数组态、读回来必须还是对象态（AGENTS §3）。"""
        question = self._editor_question(
            stem="扩展往返题：求 $\\varnothing$ 的子集个数。",
            extensions={
                "org.jiuzhang.editor": {"grade": "高一"},
                "com.example.handwriting": {"stroke": 2},
            },
        )
        status, created = self._request(
            f"/api/bank/plugins/{PLUGIN_ID}/questions", "POST",
            {"question": question}, token=True,
        )
        self.assertEqual(status, 201, created)
        self.assertEqual(created["extensions"]["com.example.handwriting"], {"stroke": 2})
        self.assertEqual(created["extensions"]["org.jiuzhang.editor"], {"grade": "高一"})

        con = sqlite3.connect(self.seed_path)
        try:
            rows = {
                (str(row[0]), str(row[1]), str(row[2]))
                for row in con.execute(
                    "SELECT namespace, ext_key, ext_value FROM question_extensions"
                    " WHERE question_id = ?", (created["id"],)
                )
            }
        finally:
            con.close()
        self.assertIn(("com.example.handwriting", "stroke", "2"), rows)
        self.assertIn(("org.jiuzhang.editor", "grade", "高一"), rows)

    def test_z6_create_keeps_proof_and_rejects_removed_types(self) -> None:
        """五型字典只收 proof；choice / unknown 已下架，写入必须 422。"""
        status, created = self._request(
            f"/api/bank/plugins/{PLUGIN_ID}/questions", "POST",
            {"question": self._editor_question(
                stem="新题型 proof：$x^2$ 的证明题", type="proof")},
            token=True,
        )
        self.assertEqual(status, 201, created)
        status, fetched = self._request(
            f"/api/bank/plugins/{PLUGIN_ID}/questions/{created['id']}"
        )
        self.assertEqual(status, 200)
        self.assertEqual(fetched["type"], "proof")
        for question_type in ("choice", "unknown"):
            status, _ = self._request(
                f"/api/bank/plugins/{PLUGIN_ID}/questions", "POST",
                {"question": self._editor_question(
                    stem=f"已下架题型 {question_type}", type=question_type)},
                token=True,
            )
            self.assertEqual(status, 422, question_type)

    def test_z7_create_links_known_topic_and_rejects_unknown_one(self) -> None:
        status, data = self._request(
            f"/api/bank/plugins/{PLUGIN_ID}/questions", "POST",
            {"question": self._editor_question(
                stem="挂纲失败题：$\\mathbb{R}$ 上的恒等式",
                taxonomy={"exam_point_ids": ["tp_kxdeadc0de"]})},
            token=True,
        )
        self.assertEqual(status, 422, data)
        self.assertIn("考点编码不在字典里", wire.dumps(data, ensure_ascii=False))

        status, created = self._request(
            f"/api/bank/plugins/{PLUGIN_ID}/questions", "POST",
            {"question": self._editor_question(
                stem="挂纲成功题：$\\varnothing$ 与 $\\{\\varnothing\\}$ 的区别",
                taxonomy={"exam_point_ids": [self.outline["kx"]]})},
            token=True,
        )
        self.assertEqual(status, 201, created)
        self.assertEqual(created["taxonomy"]["exam_point_ids"], [self.outline["kx"]])

    def test_grade_filter_matches_exactly(self) -> None:
        status, data = self._request(
            f"/api/bank/plugins/{PLUGIN_ID}/questions?" + self._query(grade="高一", page_size=100)
        )
        self.assertEqual(status, 200)
        self.assertEqual(data["total"], 40)
        self.assertTrue(all(item["grade"] == "高一" for item in data["items"]))

    def test_filters_combine_and_paginate(self) -> None:
        url = f"/api/bank/plugins/{PLUGIN_ID}/questions?" + self._query(
            grade="高二", difficulty="L2", page=2, page_size=5
        )
        status, data = self._request(url)
        self.assertEqual(status, 200)
        self.assertEqual(data["total"], 14)   # 高二 & L2：41..80 中 ≡2 (mod 3) 的 14 题
        self.assertEqual(len(data["items"]), 5)
        self.assertEqual(data["page"], 2)
        self.assertEqual(data["total_pages"], 3)
        self.assertTrue(all(item["grade"] == "高二" for item in data["items"]))
        self.assertTrue(all(item["difficulty"] == "L2" for item in data["items"]))

    def test_legacy_difficulty_alias_is_normalized(self) -> None:
        """1.0 的旧难度值仍能筛，但出参只给 L 码（契约 2.0 口径）。"""
        url = f"/api/bank/plugins/{PLUGIN_ID}/questions?" + self._query(
            difficulty="medium", page_size=20
        )
        status, data = self._request(url)
        self.assertEqual(status, 200)
        self.assertEqual(data["total"], 40)   # medium→L2：20..40 与 60..79 各半
        self.assertTrue(all(item["difficulty"] == "L2" for item in data["items"]))

    def test_chinese_search(self) -> None:
        status, data = self._request(
            f"/api/bank/plugins/{PLUGIN_ID}/questions?" + self._query(q="第 7 题", page_size=50)
        )
        self.assertEqual(status, 200)
        self.assertGreaterEqual(data["total"], 1)
        self.assertTrue(any("第 7 题" in item["stem"] for item in data["items"]))

    def test_sql_injection_is_a_literal_search(self) -> None:
        for payload in ("' OR 1=1 --", "%' OR '1'='1", "'; DROP TABLE questions; --", "%", "_"):
            status, data = self._request(
                f"/api/bank/plugins/{PLUGIN_ID}/questions?" + self._query(q=payload)
            )
            self.assertEqual(status, 200, payload)
            self.assertEqual(data["total"], 0, payload)
        status, data = self._request(f"/api/bank/plugins/{PLUGIN_ID}/stats")
        self.assertEqual(status, 200)
        self.assertEqual(data["total"], 120)   # 表还在

    def test_illegal_plugin_id(self) -> None:
        status, data = self._request("/api/bank/plugins/../../etc/questions")
        self.assertIn(status, (400, 404))

    def test_get_question_and_404(self) -> None:
        status, data = self._request(f"/api/bank/plugins/{PLUGIN_ID}/questions/q_test_000001")
        self.assertEqual(status, 200)
        self.assertEqual(data["id"], "q_test_000001")
        status, _ = self._request(f"/api/bank/plugins/{PLUGIN_ID}/questions/q_missing_0001")
        self.assertEqual(status, 404)

    def test_random_respects_filter(self) -> None:
        for _ in range(10):
            status, data = self._request(
                f"/api/bank/plugins/{PLUGIN_ID}/random?" + self._query(grade="高三", difficulty="hard")
            )
            self.assertEqual(status, 200)
            self.assertEqual(data["grade"], "高三")
            self.assertEqual(data["difficulty"], "L3")

    def test_concurrent_reads_no_deadlock(self) -> None:
        grades = ["高一", "高二", "高三", ""]

        def hit(index: int) -> int:
            status, data = self._request(
                f"/api/bank/plugins/{PLUGIN_ID}/questions?"
                + self._query(grade=grades[index % 4], page=(index % 3) + 1, page_size=12)
            )
            if status != 200:
                raise AssertionError(f"HTTP {status}: {data}")
            return data["total"]

        with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
            results = list(pool.map(hit, range(96)))
        self.assertEqual(len(results), 96)
        self.assertTrue(all(isinstance(value, int) for value in results))

    # ---------- 题篮 ----------
    def test_basket_requires_token(self) -> None:
        status, _ = self._request(
            "/api/basket", "POST", {"plugin_id": PLUGIN_ID, "ids": ["q_test_000001"]}
        )
        self.assertEqual(status, 401)
        status, _ = self._request("/api/basket/q_test_000001", "DELETE")
        self.assertEqual(status, 401)
        status, _ = self._request("/api/basket", "DELETE")
        self.assertEqual(status, 401)

    def test_basket_lifecycle(self) -> None:
        self._request("/api/basket", "DELETE", token=True)
        status, data = self._request("/api/basket")
        self.assertEqual(status, 200)
        self.assertEqual(data["total"], 0)

        status, data = self._request(
            "/api/basket", "POST",
            {"plugin_id": PLUGIN_ID, "ids": ["q_test_000001", "q_test_000002"]},
            token=True,
        )
        self.assertEqual(status, 200)
        self.assertEqual(data["total"], 2)

        # 重复加不重复计数
        status, data = self._request(
            "/api/basket", "POST", {"plugin_id": PLUGIN_ID, "id": "q_test_000001"}, token=True
        )
        self.assertEqual(status, 200)
        self.assertEqual(data["total"], 2)

        status, data = self._request("/api/basket?expand=true")
        self.assertEqual(status, 200)
        self.assertEqual(len(data["items"]), 2)
        self.assertIn("stem", data["items"][0]["question"])

        status, data = self._request("/api/basket/q_test_000001", "DELETE", token=True)
        self.assertEqual(status, 200)
        self.assertEqual(data["total"], 1)

        status, data = self._request("/api/basket", "DELETE", token=True)
        self.assertEqual(status, 200)
        self.assertEqual(data["total"], 0)

    def test_basket_rejects_unknown_and_oversize(self) -> None:
        self._request("/api/basket", "DELETE", token=True)
        status, _ = self._request(
            "/api/basket", "POST", {"plugin_id": PLUGIN_ID, "ids": ["q_nope_000001"]}, token=True
        )
        self.assertEqual(status, 400)
        status, _ = self._request(
            "/api/basket", "POST",
            {"plugin_id": PLUGIN_ID, "ids": [f"q_test_{index:06d}" for index in range(1, 202)]},
            token=True,
        )
        self.assertEqual(status, 400)
        status, data = self._request("/api/basket")
        self.assertEqual(data["total"], 0)

    def test_basket_survives_a_tampered_file(self) -> None:
        """`basket.toml` 是人能改的文件：缺 plugin_id 的条目只得出局，不许把读接口打成 500。

        展开读题时宿主按 plugin_id 分组取题，旧过滤器只验 question_id，
        一条缺库的条目会让 ``item["plugin_id"]`` 抛 KeyError 整篮判死。
        """
        self._request("/api/basket", "DELETE", token=True)
        (self.data_dir / "basket.toml").write_text(
            "[[items]]\n"
            'question_id = "q_test_000001"\n\n'
            "[[items]]\n"
            'question_id = "q_test_000002"\n'
            f'plugin_id = "{PLUGIN_ID}"\n\n'
            "[[items]]\n"
            'question_id = ""\n'
            f'plugin_id = "{PLUGIN_ID}"\n',
            encoding="utf-8",
        )
        status, data = self._request("/api/basket")
        self.assertEqual(status, 200)
        self.assertEqual(data["total"], 1)
        self.assertEqual(data["items"][0]["question_id"], "q_test_000002")
        status, expand = self._request("/api/basket?expand=true")
        self.assertEqual(status, 200)
        self.assertEqual(expand["total"] + expand["missing"], 1)
        self._request("/api/basket", "DELETE", token=True)

    # ---------- 录题写入（v0.6.2） ----------
    def _editor_question(self, **overrides) -> dict:
        document = {
            "schema_version": "1.0",
            "type": "fill_blank",
            "stem": "录题契约题：已知 $x^2-5x+6=0$，则 $x=$ ＿＿＿＿。",
            "answer": {"kind": "expression", "content": "$x=2$ 或 $x=3$", "final": "2,3"},
            "solution": "因式分解得 $(x-2)(x-3)=0$。",
            "difficulty": "basic",
            "tags": ["一元二次方程", "因式分解"],
            "extensions": {"org.jiuzhang.editor": {"grade": "高一"}},
            "meta": {"status": "published", "author": "录题工作台"},
        }
        document.update(overrides)
        return document

    def test_z1_create_requires_token(self) -> None:
        status, _ = self._request(
            f"/api/bank/plugins/{PLUGIN_ID}/questions", "POST", {"question": self._editor_question()}
        )
        self.assertEqual(status, 401)

    def test_z2_create_roundtrip(self) -> None:
        status, created = self._request(
            f"/api/bank/plugins/{PLUGIN_ID}/questions", "POST",
            {"question": self._editor_question(stem="录题契约题：往返校验唯一题干 $\\dfrac{1}{2}$。")},
            token=True,
        )
        self.assertEqual(status, 201, created)
        self.assertRegex(created["id"], r"^q_[A-Za-z0-9_-]{8,64}$")
        self.assertEqual(created["meta"]["status"], "published")
        self.assertEqual(created["schema_version"], "2.1")
        self.assertEqual(created["difficulty"], "L1")   # 1.0 的 basic 由底座归一成 L1

        status, fetched = self._request(
            f"/api/bank/plugins/{PLUGIN_ID}/questions/{created['id']}"
        )
        self.assertEqual(status, 200)
        self.assertEqual(fetched["stem"], created["stem"])
        self.assertEqual(fetched["answer"]["content"], "$x=2$ 或 $x=3$")
        self.assertEqual(fetched["grade"], "高一")   # 年级由录题扩展字段落库

        status, listed = self._request(
            f"/api/bank/plugins/{PLUGIN_ID}/questions?"
            + self._query(q="往返校验唯一题干", page_size=10)
        )
        self.assertEqual(status, 200)
        self.assertTrue(any(item["id"] == created["id"] for item in listed["items"]))

    def test_z3_create_ignores_supplied_id_and_rejects_bad_schema(self) -> None:
        status, created = self._request(
            f"/api/bank/plugins/{PLUGIN_ID}/questions", "POST",
            {"question": self._editor_question(id="q_hijack_00000001")},
            token=True,
        )
        self.assertEqual(status, 201, created)
        self.assertNotEqual(created["id"], "q_hijack_00000001")

        status, data = self._request(
            f"/api/bank/plugins/{PLUGIN_ID}/questions", "POST",
            {"question": self._editor_question(stem="")}, token=True,
        )
        self.assertEqual(status, 422)
        self.assertIn("errors", data["detail"])

        status, _ = self._request(
            f"/api/bank/plugins/{PLUGIN_ID}/questions", "POST",
            {"question": self._editor_question(difficulty="impossible")}, token=True,
        )
        self.assertEqual(status, 422)

    def test_z3b_create_normalizes_latex_before_write(self) -> None:
        r"""老师粘来的 \(…\) 与 \dfrac：入库前由解析器归一，读回来就是契约口径。"""
        status, created = self._request(
            f"/api/bank/plugins/{PLUGIN_ID}/questions", "POST",
            {"question": self._editor_question(
                stem=r"录题归一：求 \(\dfrac{a}{b}\) 的值，其中 $a=1$。",
                solution=r"由 \[a=1\] 得 $b$ 任意。",
            )},
            token=True,
        )
        self.assertEqual(status, 201, created)
        self.assertEqual(created["stem"], r"录题归一：求 $\dfrac{a}{b}$ 的值，其中 $a=1$。")
        self.assertEqual(created["solution"], "由 $$a=1$$ 得 $b$ 任意。")

    def test_z3c_create_rejects_broken_formula(self) -> None:
        status, data = self._request(
            f"/api/bank/plugins/{PLUGIN_ID}/questions", "POST",
            {"question": self._editor_question(stem=r"录题防呆：求 $x^{2}$ 的值，缺右定界符 $")},
            token=True,
        )
        self.assertEqual(status, 422)
        self.assertIn("unbalanced_math", " ".join(data["detail"]["errors"]))

    def test_z4_create_multiple_choice_options(self) -> None:
        question = self._editor_question(
            type="multiple_choice",
            stem="录题契约题：下列各数中，哪些是有理数？",
            options=[
                {"key": "A", "content": "$\\dfrac{1}{2}$"},
                {"key": "B", "content": "$\\sqrt{2}$"},
                {"key": "C", "content": "$0.\\overline{3}$"},
                {"key": "D", "content": "$\\pi$"},
            ],
            answer={"kind": "choice", "choice_keys": ["A", "C"], "final": "AC"},
        )
        status, created = self._request(
            f"/api/bank/plugins/{PLUGIN_ID}/questions", "POST",
            {"question": question}, token=True,
        )
        self.assertEqual(status, 201, created)
        self.assertEqual([item["key"] for item in created["options"]], ["A", "B", "C", "D"])
        self.assertEqual(created["answer"]["choice_keys"], ["A", "C"])

    # ---------- v0.7.1：选项配图往返、更新保图、组卷取数、删题只删自身 ----------
    def _rich_choice(self, **overrides) -> dict:
        question = self._editor_question(
            type="single_choice",
            stem="录题契约题（配图）：如图，$f(x)=x^2-5x+6$ 的零点是（　　）",
            options=[
                {"key": "A", "content": "$1$", "image_ids": ["img_probe_a"]},
                {"key": "B", "content": "$2$"},
                {"key": "C", "content": "$2$ 或 $3$"},
                {"key": "D", "content": "$4$"},
            ],
            answer={"kind": "choice", "choice_keys": ["C"], "final": "C"},
        )
        question["images"] = [
            {"id": "img_probe_a", "role": "option", "option_key": "A",
             "uri": "/static/uploads/probe.png", "alt": "函数图象"}
        ]
        question.update(overrides)
        return question

    def test_z5_option_image_ids_round_trip(self) -> None:
        status, created = self._request(
            f"/api/bank/plugins/{PLUGIN_ID}/questions", "POST",
            {"question": self._rich_choice()}, token=True,
        )
        self.assertEqual(status, 201, created)
        status, fetched = self._request(
            f"/api/bank/plugins/{PLUGIN_ID}/questions/{created['id']}"
        )
        self.assertEqual(status, 200)
        option_a = next(item for item in fetched["options"] if item["key"] == "A")
        self.assertEqual(option_a.get("image_ids"), ["img_probe_a"], "选项配图必须原样读回")
        self.assertTrue(any(item["id"] == "img_probe_a" for item in fetched.get("images", [])),
                        "配图资产数组必须随题落库")

    def test_z6_update_preserves_image_ids(self) -> None:
        status, created = self._request(
            f"/api/bank/plugins/{PLUGIN_ID}/questions", "POST",
            {"question": self._rich_choice()}, token=True,
        )
        self.assertEqual(status, 201, created)
        qid = created["id"]
        # 老师只改题干、不带 options：更新不得把选项配图洗掉（服务端保图）
        status, _ = self._request(
            f"/api/bank/plugins/{PLUGIN_ID}/questions/{qid}", "PATCH",
            {"question": {"stem": "录题契约题（配图·已改题干）：$f(x)=x^2-5x+6$ 的零点为（　　）"}},
            token=True,
        )
        self.assertEqual(status, 200)
        status, fetched = self._request(f"/api/bank/plugins/{PLUGIN_ID}/questions/{qid}")
        option_a = next(item for item in fetched["options"] if item["key"] == "A")
        self.assertEqual(option_a.get("image_ids"), ["img_probe_a"], "改题干不得丢选项配图")
        self.assertTrue(any(item["id"] == "img_probe_a" for item in fetched.get("images", [])))

    def test_z7_basket_expand_returns_full_document(self) -> None:
        """组卷只吃 basket.expand 的整题：配图、答案、年级必须齐，否则 A4 缺件。"""
        status, created = self._request(
            f"/api/bank/plugins/{PLUGIN_ID}/questions", "POST",
            {"question": self._rich_choice()}, token=True,
        )
        self.assertEqual(status, 201, created)
        status, _ = self._request(
            "/api/basket", "POST", {"plugin_id": PLUGIN_ID, "id": created["id"]}, token=True
        )
        self.assertEqual(status, 200)
        status, basket = self._request("/api/basket?expand=true")
        self.assertEqual(status, 200)
        item = next((entry for entry in basket["items"] if entry["question"]["id"] == created["id"]), None)
        self.assertIsNotNone(item, "入篮题没在展开结果里")
        document = item["question"]
        self.assertTrue(any(o.get("image_ids") for o in document["options"]),
                        "组卷取数必须带选项配图")
        self.assertEqual(document["answer"]["final"], "C")
        self.assertEqual(document["grade"], "高一")

    def test_z13_delete_removes_only_the_question(self) -> None:
        """删题只删这道题：关联级联摘净，共享的大纲节点与他人题不受牵连。"""
        kx = self.outline["kx"]
        status, created = self._request(
            f"/api/bank/plugins/{PLUGIN_ID}/questions", "POST",
            {"question": self._rich_choice(taxonomy={"exam_point_ids": [kx]})}, token=True,
        )
        self.assertEqual(status, 201, created)
        qid = created["id"]

        status, _ = self._request(
            f"/api/bank/plugins/{PLUGIN_ID}/questions/{qid}", "DELETE", token=True
        )
        self.assertEqual(status, 200)
        status, _ = self._request(f"/api/bank/plugins/{PLUGIN_ID}/questions/{qid}")
        self.assertEqual(status, 404, "删后应查无此题")

        con = sqlite3.connect(self.seed_path)
        try:
            deleted_at = con.execute(
                "SELECT deleted_at FROM questions WHERE id = ?", (qid,)
            ).fetchone()[0]
            self.assertIsNotNone(deleted_at, "v15 删题走软删，deleted_at 必须落时间")
            self.assertEqual(
                con.execute(
                    "SELECT COUNT(*) FROM dim_exam_points WHERE code = ?", (kx,)
                ).fetchone()[0], 1, "删一题不得删共享大纲节点")
            self.assertEqual(
                con.execute(
                    "SELECT COUNT(*) FROM question_exam_map m"
                    " JOIN dim_exam_points d ON d.id = m.exam_point_id"
                    " WHERE m.question_id = 'q_test_000001' AND d.code = ?", (kx,)
                ).fetchone()[0], 1, "原题仍挂在同一考点")
        finally:
            con.close()

    def test_z14_delete_requires_token_and_rejects_unknown(self) -> None:
        status, _ = self._request(
            f"/api/bank/plugins/{PLUGIN_ID}/questions/q_test_000001", "DELETE"
        )
        self.assertEqual(status, 401, "删题必须带令牌")
        status, _ = self._request(
            f"/api/bank/plugins/{PLUGIN_ID}/questions/q_does_not_exist", "DELETE", token=True
        )
        self.assertEqual(status, 404, "删不存在的题应 404")


    def test_z8_review_queue_groups_and_filters(self) -> None:
        """不给 flag 就是整条待审队列；分组计数必须与逐题标记自洽。"""
        status, data = self._request(f"/api/bank/plugins/{PLUGIN_ID}/review?page_size=50")
        self.assertEqual(status, 200)
        self.assertEqual(data["total"], data["summary"]["total"])
        self.assertGreaterEqual(data["total"], 1)
        for item in data["items"]:
            flags = (item["extensions"].get("org.jiuzhang.core-bank.migration") or {}).get("flags")
            self.assertTrue(flags, item["id"])
        counts = {item["name"]: item["count"] for item in data["summary"]["flags"]}
        self.assertEqual(sum(counts.values()), data["total"])   # 夹具里每题只带一个标记
        self.assertIn("answer_absent", counts)

        status, only = self._request(
            f"/api/bank/plugins/{PLUGIN_ID}/review?" + self._query(flag="answer_absent", page_size=50)
        )
        self.assertEqual(status, 200)
        self.assertEqual(only["total"], counts["answer_absent"])
        self.assertTrue(all(
            "answer_absent" in item["extensions"]["org.jiuzhang.core-bank.migration"]["flags"]
            for item in only["items"]
        ))

        status, bad = self._request(f"/api/bank/plugins/{PLUGIN_ID}/review?flag=nonsense")
        self.assertEqual(status, 400, bad)

    def test_z9_update_requires_token_and_clears_flags(self) -> None:
        target = "q_test_000037"   # 夹具里带 answer_absent 标记的单选题
        status, _ = self._request(
            f"/api/bank/plugins/{PLUGIN_ID}/questions/{target}", "PATCH",
            {"question": {"answer": {"kind": "choice", "choice_keys": ["C"], "final": "C"}}},
        )
        self.assertEqual(status, 401)

        status, before = self._request(f"/api/bank/plugins/{PLUGIN_ID}/questions/{target}")
        self.assertEqual(status, 200)
        self.assertIn("answer_absent",
                      before["extensions"]["org.jiuzhang.core-bank.migration"]["flags"])
        status, queue_before = self._request(f"/api/bank/plugins/{PLUGIN_ID}/review?page_size=1")
        total_before = queue_before["summary"]["total"]

        status, fixed = self._request(
            f"/api/bank/plugins/{PLUGIN_ID}/questions/{target}", "PATCH",
            {"question": {
                "answer": {"kind": "choice", "choice_keys": ["C"], "final": "C"},
                "clear_flags": ["answer_absent"],
            }},
            token=True,
        )
        self.assertEqual(status, 200, fixed)
        self.assertEqual(fixed["answer"]["choice_keys"], ["C"])
        self.assertNotIn("org.jiuzhang.core-bank.migration", fixed["extensions"])
        self.assertGreaterEqual(fixed["meta"]["updated_at"], before["meta"]["updated_at"])

        status, listed = self._request(f"/api/bank/plugins/{PLUGIN_ID}/questions/{target}")
        self.assertEqual(status, 200)
        self.assertNotIn("org.jiuzhang.core-bank.migration", listed["extensions"])
        self.assertEqual(listed["answer"]["final"], "C")
        status, queue_after = self._request(f"/api/bank/plugins/{PLUGIN_ID}/review?page_size=1")
        self.assertEqual(queue_after["summary"]["total"], total_before - 1)   # 修一条少一条

    def test_z10_update_rejects_unknown_flag_and_keeps_row_intact(self) -> None:
        target = "q_test_000020"
        status, data = self._request(
            f"/api/bank/plugins/{PLUGIN_ID}/questions/{target}", "PATCH",
            {"question": {"clear_flags": ["definitely_not_a_flag"]}}, token=True,
        )
        self.assertEqual(status, 422, data)
        self.assertIn("未知审核标记", wire.dumps(data, ensure_ascii=False))
        status, listed = self._request(f"/api/bank/plugins/{PLUGIN_ID}/questions/{target}")
        self.assertIn("structure_conflict",
                      listed["extensions"]["org.jiuzhang.core-bank.migration"]["flags"])

        # 清一个该题没有的合法标记 = 幂等空操作，不报错也不动数据
        status, idempotent = self._request(
            f"/api/bank/plugins/{PLUGIN_ID}/questions/{target}", "PATCH",
            {"question": {"clear_flags": ["answer_absent"]}}, token=True,
        )
        self.assertEqual(status, 200, idempotent)
        self.assertIn("structure_conflict",
                      idempotent["extensions"]["org.jiuzhang.core-bank.migration"]["flags"])

        status, missing = self._request(
            f"/api/bank/plugins/{PLUGIN_ID}/questions/q_does_not_exist", "PATCH",
            {"question": {"stem": "越权改题"}}, token=True,
        )
        self.assertEqual(status, 404, missing)

    def test_z11_update_can_change_type_for_structure_conflict(self) -> None:
        target = "q_test_000020"   # 选项拆不出来的那道：改判成解答题
        status, fixed = self._request(
            f"/api/bank/plugins/{PLUGIN_ID}/questions/{target}", "PATCH",
            {"question": {"type": "solution", "clear_flags": ["structure_conflict"]}},
            token=True,
        )
        self.assertEqual(status, 200, fixed)
        self.assertEqual(fixed["type"], "solution")
        self.assertNotIn("options", fixed)   # 存储层强制「无选项题型 options 为空数组」
        self.assertNotIn("org.jiuzhang.core-bank.migration", fixed["extensions"])
        status, listed = self._request(
            f"/api/bank/plugins/{PLUGIN_ID}/questions?" + self._query(q="第 20 题", page_size=20)
        )
        self.assertTrue(any(item["id"] == target and item["type"] == "solution"
                            for item in listed["items"]))

    def test_z12_update_can_remount_topics(self) -> None:
        """考点挂载可由输入端改写：挂上真考点后按该考点取题要捞得到；清空则整组摘掉。"""
        target = "q_test_000002"
        status, before = self._request(f"/api/bank/plugins/{PLUGIN_ID}/questions/{target}")
        self.assertEqual(status, 200)
        self.assertNotIn("exam_point_ids", before.get("taxonomy") or {})

        status, fixed = self._request(
            f"/api/bank/plugins/{PLUGIN_ID}/questions/{target}", "PATCH",
            {"question": {"taxonomy": {"exam_point_ids": [self.outline["kx"]]}}}, token=True,
        )
        self.assertEqual(status, 200, fixed)
        self.assertEqual(fixed["taxonomy"]["exam_point_ids"], [self.outline["kx"]])
        self.assertEqual(fixed["taxonomy"]["section"], "1.1 集合的概念")

        status, listed = self._request(
            f"/api/bank/plugins/{PLUGIN_ID}/questions?"
            + self._query(topic=self.outline["kx"], page_size=10)
        )
        self.assertEqual(status, 200)
        self.assertIn(target, [item["id"] for item in listed["items"]])

        # 键缺失 = 保持原关系；显式空数组才是清空。
        status, cleared = self._request(
            f"/api/bank/plugins/{PLUGIN_ID}/questions/{target}", "PATCH",
            {"question": {"taxonomy": {"exam_point_ids": []}}}, token=True,
        )
        self.assertEqual(status, 200, cleared)
        self.assertNotIn("exam_point_ids", cleared.get("taxonomy") or {})
        status, after = self._request(
            f"/api/bank/plugins/{PLUGIN_ID}/questions?"
            + self._query(topic=self.outline["kx"], page_size=5)
        )
        self.assertEqual(status, 200)
        # 摘掉这道题后，该考点子树只剩夹具里预挂的 q_test_000001
        self.assertEqual(after["total"], 1)
        self.assertEqual([item["id"] for item in after["items"]], ["q_test_000001"])

    def test_z12b_secondary_topics_survive_read_modify_write(self) -> None:
        """读—改—写整圈回来：插件原样回传 taxonomy 时，副考点一个都不许丢。

        锁的是「读路径只回首个挂载、写路径先 DELETE 再按入参重插」这条静默丢数路径——
        老师用录题插件改个题干，副考点就该原地蒸发，单靠 z12 那种「只挂一个」的夹具测不出来。
        """
        target = "q_test_000001"
        both = [self.outline["kx"], self.outline["kx2"]]
        status, before = self._request(f"/api/bank/plugins/{PLUGIN_ID}/questions/{target}")
        self.assertEqual(status, 200)
        self.assertEqual(before["taxonomy"]["exam_point_ids"], both)

        status, saved = self._request(
            f"/api/bank/plugins/{PLUGIN_ID}/questions/{target}", "PATCH",
            {"question": {"stem": before["stem"] + "（改过一次）", "taxonomy": before["taxonomy"]}},
            token=True,
        )
        self.assertEqual(status, 200, saved)
        self.assertEqual(saved["taxonomy"]["exam_point_ids"], both, "逐字回传后副考点必须还在")
        status, after = self._request(f"/api/bank/plugins/{PLUGIN_ID}/questions/{target}")
        self.assertEqual(after["taxonomy"]["exam_point_ids"], both, "重新读取也要是两条")

        status, listed = self._request(
            f"/api/bank/plugins/{PLUGIN_ID}/questions?"
            + self._query(topic=self.outline["kx2"], page_size=10)
        )
        self.assertEqual(status, 200, listed)
        self.assertIn(target, [item["id"] for item in listed["items"]], "副考点子树要捞得到这道题")

        con = sqlite3.connect(self.seed_path)
        try:
            rows = {
                str(row[0]) for row in con.execute(
                    "SELECT d.code FROM question_exam_map m"
                    " JOIN dim_exam_points d ON d.id = m.exam_point_id"
                    " WHERE m.question_id = ?", (target,)
                )
            }
        finally:
            con.close()
        self.assertEqual(rows, set(both), "主副考点都必须留在关系表里，不得被顶掉或复制")

    # ---------- 军令 #21 任务三：旧题库三条录题路径 + 一题多卷 + 原生上传 ----------
    def test_z15_tags_and_taxonomy_names_round_trip(self) -> None:
        """旧库的 tags_json / taxonomy_json 入口：写入要落得住，读回要原样。

        七表结构没有 tags 列：底座沿用 grade/taxonomy/images 的既有做法把它存进
        core-bank 自己的 extensions 键，读路径再还原成契约根字段。
        """
        question = self._editor_question(
            stem="旧分类入口：教材名、章节名与自由标签都要读得回来。",
            tags=["一元二次方程", "因式分解"],
            taxonomy={"textbook": "人教A版", "chapter": "2. 一元二次函数", "section": "2.1 方程"},
        )
        status, created = self._request(
            f"/api/bank/plugins/{PLUGIN_ID}/questions", "POST",
            {"question": question}, token=True,
        )
        self.assertEqual(status, 201, created)
        self.assertEqual(created["tags"], ["一元二次方程", "因式分解"])
        self.assertEqual(created["taxonomy"]["textbook"], "人教A版")
        self.assertEqual(created["taxonomy"]["chapter"], "2. 一元二次函数")
        self.assertEqual(created["taxonomy"]["section"], "2.1 方程")

        status, saved = self._request(
            f"/api/bank/plugins/{PLUGIN_ID}/questions/{created['id']}", "PATCH",
            {"question": {"tags": ["判别式"]}}, token=True,
        )
        self.assertEqual(status, 200, saved)
        self.assertEqual(saved["tags"], ["判别式"], "改标签后旧标签不得残留")
        self.assertEqual(saved["taxonomy"]["chapter"], "2. 一元二次函数")

        con = sqlite3.connect(self.seed_path)
        try:
            entries = {
                (str(row[0]), str(row[1]), str(row[2]))
                for row in con.execute(
                    "SELECT namespace, ext_key, ext_value FROM question_extensions"
                    " WHERE question_id = ?", (created["id"],)
                )
            }
        finally:
            con.close()
        self.assertIn(
            ("org.jiuzhang.core-bank.tags", "tags.0", "判别式"), entries
        )
        self.assertIn(
            ("org.jiuzhang.bank-engine.taxonomy", "chapter", "2. 一元二次函数"),
            entries,
        )

        # 清空也要落得住：旧标签与旧教材名不能因为 extensions 里还留着就复活
        status, cleared = self._request(
            f"/api/bank/plugins/{PLUGIN_ID}/questions/{created['id']}", "PATCH",
            {"question": {"tags": [], "taxonomy": {
                "exam_point_ids": [], "knowledge_point_ids": []}}}, token=True,
        )
        self.assertEqual(status, 200, cleared)
        self.assertNotIn("tags", cleared)
        self.assertNotIn("taxonomy", cleared)
        con = sqlite3.connect(self.seed_path)
        try:
            namespaces = {
                str(row[0]) for row in con.execute(
                    "SELECT DISTINCT namespace FROM question_extensions"
                    " WHERE question_id = ?", (created["id"],)
                )
            }
        finally:
            con.close()
        self.assertNotIn("org.jiuzhang.core-bank.tags", namespaces)
        self.assertNotIn("org.jiuzhang.bank-engine.taxonomy", namespaces)

    def test_z16_multi_paper_sources_round_trip(self) -> None:
        """来源路径：主卷走契约 ``source``，额外原卷走关系表，各自带原卷题号。"""
        question = self._editor_question(
            stem="来源路径：一题挂三张原卷，题号各不相同。",
            source={"paper_title": "2024 届高三一模·数学", "year": 2024,
                    "exam_type": "一模", "question_no": "7"},
        )
        status, created = self._request(
            f"/api/bank/plugins/{PLUGIN_ID}/questions", "POST",
            {"question": question, "sources": [
                {"paper_title": "2023 届高二期末·数学", "year": 2023, "question_no": "12"},
                {"paper_title": "校本练习卷（无年份）", "question_no": "3", "school": "九章中学"},
            ]}, token=True,
        )
        self.assertEqual(status, 201, created)
        self.assertEqual(created["source"]["paper_title"], "2024 届高三一模·数学")
        self.assertEqual(created["source"]["question_no"], "7")

        status, sources = self._request(
            f"/api/bank/plugins/{PLUGIN_ID}/questions/{created['id']}/sources"
        )
        self.assertEqual(status, 200, sources)
        self.assertEqual([item["paper_title"] for item in sources["items"]],
                         ["2024 届高三一模·数学", "2023 届高二期末·数学", "校本练习卷（无年份）"])
        self.assertEqual([item["question_no"] for item in sources["items"]], ["7", "12", "3"])
        self.assertEqual(sources["items"][2]["school"], "九章中学")

        # 改来源同样是整组替换：新列表里没有的卷子必须退场，不能被悄悄留着
        status, saved = self._request(
            f"/api/bank/plugins/{PLUGIN_ID}/questions/{created['id']}", "PATCH",
            {"question": {"stem": "来源路径：改过一次来源。"},
             "sources": [{"paper_title": "2025 届高三二模·数学", "year": 2025,
                          "question_no": "9"}]},
            token=True,
        )
        self.assertEqual(status, 200, saved)
        self.assertEqual(saved["stem"], "来源路径：改过一次来源。")
        status, replaced = self._request(
            f"/api/bank/plugins/{PLUGIN_ID}/questions/{created['id']}/sources"
        )
        self.assertEqual([item["paper_title"] for item in replaced["items"]],
                         ["2024 届高三一模·数学", "2025 届高三二模·数学"])

        # 显式空数组 = 只留主卷；省略 sources = 不动原挂载
        status, _ = self._request(
            f"/api/bank/plugins/{PLUGIN_ID}/questions/{created['id']}", "PATCH",
            {"question": {}, "sources": []}, token=True,
        )
        self.assertEqual(status, 200)
        status, only_primary = self._request(
            f"/api/bank/plugins/{PLUGIN_ID}/questions/{created['id']}/sources"
        )
        self.assertEqual([item["question_no"] for item in only_primary["items"]], ["7"])

        # 主卷也要能清：source 显式置空 + sources 空数组 → 关系表整组退场
        status, cleared = self._request(
            f"/api/bank/plugins/{PLUGIN_ID}/questions/{created['id']}", "PATCH",
            {"question": {"source": None}, "sources": []}, token=True,
        )
        self.assertEqual(status, 200, cleared)
        self.assertNotIn("source", cleared)
        status, none_left = self._request(
            f"/api/bank/plugins/{PLUGIN_ID}/questions/{created['id']}/sources"
        )
        self.assertEqual(none_left["items"], [])

        status, rejected = self._request(
            f"/api/bank/plugins/{PLUGIN_ID}/questions", "POST",
            {"question": self._editor_question(stem="来源路径：字段拼错必须拒。"),
             "sources": [{"paper_title": "拼错的卷子", "question_noo": "1"}]},
            token=True,
        )
        self.assertEqual(status, 422, rejected)
        self.assertIn("question_noo", " ".join(rejected["detail"]["errors"]))

    def test_z17_native_upload_feeds_images_and_option_ids(self) -> None:
        """原生上传链路：/api/assets 落盘 → images 数组 → 选项 image_ids 往返。"""
        png = (
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
        )
        status, asset = self._request(
            "/api/assets", "POST", {"data_url": "data:image/png;base64," + png}, token=True
        )
        self.assertEqual(status, 201, asset)
        self.assertRegex(asset["id"], r"^img_[A-Za-z0-9_-]{1,63}$")
        self.assertTrue(asset["uri"].startswith("/static/uploads/"))
        self.assertTrue((self.data_dir / "uploads" / Path(asset["uri"]).name).is_file(),
                        "上传后文件要真落在 uploads 里")

        question = self._editor_question(
            type="single_choice",
            stem="原生上传：题干一张、选项 A 一张。",
            options=[
                {"key": "A", "content": "", "image_ids": [asset["id"]]},
                {"key": "B", "content": "$2$"},
                {"key": "C", "content": "$3$"},
                {"key": "D", "content": "$4$"},
            ],
            answer={"kind": "choice", "choice_keys": ["A"], "final": "A"},
            images=[
                {"id": asset["id"], "role": "option", "option_key": "A", "uri": asset["uri"]},
                {"id": "img_stem000001", "role": "stem", "uri": "/static/uploads/probe.png"},
            ],
        )
        status, created = self._request(
            f"/api/bank/plugins/{PLUGIN_ID}/questions", "POST",
            {"question": question}, token=True,
        )
        self.assertEqual(status, 201, created)
        self.assertEqual([item["id"] for item in created["images"]],
                         [asset["id"], "img_stem000001"])
        self.assertEqual(created["options"][0]["image_ids"], [asset["id"]])

        status, fetched = self._request(
            f"/api/bank/plugins/{PLUGIN_ID}/questions/{created['id']}"
        )
        self.assertEqual(status, 200)
        self.assertEqual(fetched["options"][0]["image_ids"], [asset["id"]],
                         "选项图片关联读回后不能丢")

    # ---------- 配图边界 ----------
    def test_upload_serving_and_traversal(self) -> None:
        with urllib.request.urlopen(self.base + "/static/uploads/probe.png", timeout=5) as response:
            self.assertEqual(response.status, 200)
            self.assertEqual(response.headers.get("X-Content-Type-Options"), "nosniff")

        for path in (
            "/static/uploads/%2e%2e%2Fjiuzhang.db",
            "/static/uploads/..%2F..%2Fjiuzhang.db",
            "/static/uploads/%2e%2e/%2e%2e/data/jiuzhang.db",
            "/static/uploads/probe.exe",
        ):
            try:
                with urllib.request.urlopen(self.base + path, timeout=5) as response:
                    self.fail(f"{path} 不应可读（HTTP {response.status}）")
            except urllib.error.HTTPError as error:
                self.assertIn(error.code, (403, 404), path)


class MigratedBankIntegrityTest(unittest.TestCase):
    """真实迁移产物：456 道真题在新表上必须装配得回来、过得了 Schema、不造假。"""

    migrated = ROOT / "tests" / "fixtures" / "v063_migrated.db"

    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = tempfile.TemporaryDirectory()
        tmp_root = Path(cls.tmp.name)
        data_dir = tmp_root / "data"
        data_dir.mkdir(parents=True)
        cls.previous = os.environ.get("JZO_DATA_DIR")
        cls.previous_plugins = os.environ.get("JZO_PLUGINS_DIR")
        cls.previous_workspace = settings.workspace_id
        os.environ["JZO_DATA_DIR"] = str(data_dir)
        os.environ["JZO_PLUGINS_DIR"] = str(tmp_root / "plugins")
        settings.workspace_id = None
        sys.path.insert(0, str(ROOT))
        bank_v2_support.prepare_plugins_dir(tmp_root / "plugins")
        bank_v2_support.install()
        cls.engine_path = bank_v2_support.engine_db_path()
        _seed_legacy_outline(cls.engine_path, cls.migrated)
        cls.documents = _legacy_fixture_documents(cls.migrated)
        cls.report = bank_v2_support.import_questions(PLUGIN_ID, cls.documents)

    @classmethod
    def tearDownClass(cls) -> None:
        bank_v2_support.uninstall()
        if cls.previous is None:
            os.environ.pop("JZO_DATA_DIR", None)
        else:
            os.environ["JZO_DATA_DIR"] = cls.previous
        if cls.previous_plugins is None:
            os.environ.pop("JZO_PLUGINS_DIR", None)
        else:
            os.environ["JZO_PLUGINS_DIR"] = cls.previous_plugins
        settings.workspace_id = cls.previous_workspace
        cls.tmp.cleanup()

    def _documents(self) -> list[dict]:
        collected: list[dict] = []
        page = 1
        while True:
            items, _total = bank_v2_support.list_questions(
                PLUGIN_ID, page=page, page_size=100
            )
            if not items:
                return collected
            collected.extend(items)
            page += 1

    def test_seven_tables_hold_the_migrated_population(self) -> None:
        con = sqlite3.connect(f"file:{self.migrated.as_posix()}?mode=ro", uri=True)
        try:
            tables = {
                row[0] for row in con.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
                )
            }
            self.assertNotIn("bank_questions", tables)
            self.assertEqual(tables, {
                "schools", "topics", "questions", "topic_notes", "sources",
                "question_topics", "question_sources", "bank_meta",
            })
            counts = {t: con.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0] for t in tables}
            self.assertEqual(counts["questions"], 456)
            self.assertEqual(counts["question_topics"], 456)
            self.assertEqual(counts["question_sources"], 456)
            self.assertEqual(counts["topic_notes"], 150)
            self.assertEqual(list(con.execute("PRAGMA foreign_key_check")), [])
        finally:
            con.close()

    def test_every_document_survives_the_round_trip_and_passes_schema(self) -> None:
        validate_question = sdk_validate_question
        documents = self._documents()
        self.assertEqual(len(documents), 456)
        self.assertEqual(len({item["id"] for item in documents}), 456)
        for document in documents:
            validate_question(document)
            self.assertEqual(document["schema_version"], "2.1")
            self.assertIn(document["difficulty"], ("L1", "L2", "L3", "L4"))
            self.assertEqual(document["stem"].count("$") % 2, 0, document["id"])
            self.assertNotIn("\\includegraphics", document["stem"])
            if document["type"] in ("single_choice", "multiple_choice"):
                keys = [option["key"] for option in document.get("options") or []]
                self.assertEqual(keys, list("ABCDEFGH")[: len(keys)], document["id"])
            for image in document.get("images") or []:
                self.assertTrue(image["uri"].startswith("/static/uploads/"), image)

    def test_answers_without_evidence_are_omitted_not_fabricated(self) -> None:
        """31 道选择题在旧库只有硬编码 A：新库置 NULL，出参必须整个省略 answer。"""
        con = sqlite3.connect(f"file:{self.migrated.as_posix()}?mode=ro", uri=True)
        try:
            empty_choice = con.execute(
                "SELECT COUNT(*) FROM questions WHERE type IN ('single_choice','multiple_choice')"
                " AND answer IS NULL"
            ).fetchone()[0]
            empty_any = con.execute("SELECT COUNT(*) FROM questions WHERE answer IS NULL").fetchone()[0]
        finally:
            con.close()
        self.assertEqual(empty_choice, 31)
        self.assertEqual(empty_any, 53)
        missing = [item for item in self._documents() if "answer" not in item]
        self.assertEqual(len(missing), 53)

    def test_grade_and_outline_populations_match_the_legacy_wide_table(self) -> None:
        _items, g1 = bank_v2_support.list_questions(
            PLUGIN_ID, grade="高一", page_size=1
        )
        self.assertEqual(g1, 420)
        _items, l3 = bank_v2_support.list_questions(
            PLUGIN_ID, difficulty="L3", page_size=1
        )
        self.assertEqual(l3, 134)
        _items, chapter = bank_v2_support.list_questions(
            PLUGIN_ID, chapter="1. 集合与常用逻辑用语", page_size=1
        )
        self.assertGreater(chapter, 100)
        stats = bank_v2_support._call(PLUGIN_ID, "stats")
        self.assertEqual(stats["total"], 456)
        self.assertEqual({g["name"]: g["count"] for g in stats["grades"]},
                         {"高一": 420, "高三": 36})
        self.assertEqual({d["name"]: d["count"] for d in stats["difficulties"]},
                         {"L1": 42, "L2": 140, "L3": 134, "L4": 140})

    def test_outline_tree_expends_lazily_and_carries_question_counts(self) -> None:
        books = bank_v2_support.topics(PLUGIN_ID)
        self.assertEqual(len(books), 5)
        self.assertTrue(all(book["layer"] == "textbook" for book in books))
        book_one = next(book for book in books if book["name"] == "必修一")
        self.assertEqual(book_one["question_count"], 428)
        _items, subtree_total = bank_v2_support.list_questions(
            PLUGIN_ID, topic=book_one["id"], page_size=1
        )
        self.assertEqual(subtree_total, 428)
        chapters = bank_v2_support.topics(PLUGIN_ID, parent_id=book_one["id"])
        self.assertTrue(chapters)
        sections = bank_v2_support.topics(PLUGIN_ID, parent_id=chapters[0]["id"])
        self.assertTrue(all(section["parent_id"] == chapters[0]["id"] for section in sections))

    def test_topic_notes_channel_returns_teaching_notes(self) -> None:
        """v15 不再承载旧 topic_notes：节点仍可读，笔记列表为空（能力降级已登记）。"""
        con = sqlite3.connect(f"file:{self.migrated.as_posix()}?mode=ro", uri=True)
        try:
            topic_id = con.execute(
                "SELECT topic_id FROM topic_notes GROUP BY topic_id ORDER BY COUNT(*) DESC LIMIT 1"
            ).fetchone()[0]
        finally:
            con.close()
        payload = bank_v2_support._call(PLUGIN_ID, "topic_notes", topic_id)
        self.assertEqual(payload["topic"]["id"], topic_id)
        self.assertEqual(payload["notes"], [])
        with self.assertRaises(BankNotFound):
            bank_v2_support._call(PLUGIN_ID, "topic_notes", "tp_zzzzzzzzzz")


class LegacyWideTableSeedTest(unittest.TestCase):
    """v0.6.2 的 bank_questions 宽表放在 v2 文件名下：builder 备份后重建空 v15 库。

    v15 不再把结构损坏的库当成可迁移旧版；builder 走 ``.invalid-*.bak`` 备份，
    再原子重建 41 表空库，调用方拿到的仍是可读引擎而不是半成品。
    """

    def test_wide_table_database_is_backed_up_and_rebuilt(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        tmp_root = Path(tmp.name)
        data_dir = tmp_root / "data"
        plugins_dir = tmp_root / "plugins"
        data_dir.mkdir(parents=True)
        previous_data = os.environ.get("JZO_DATA_DIR")
        previous_plugins = os.environ.get("JZO_PLUGINS_DIR")
        previous_workspace = settings.workspace_id
        os.environ["JZO_DATA_DIR"] = str(data_dir)
        os.environ["JZO_PLUGINS_DIR"] = str(plugins_dir)
        settings.workspace_id = None

        def restore() -> None:
            bank_v2_support.uninstall()
            for value, var in (
                (previous_data, "JZO_DATA_DIR"),
                (previous_plugins, "JZO_PLUGINS_DIR"),
            ):
                if value is None:
                    os.environ.pop(var, None)
                else:
                    os.environ[var] = value
            settings.workspace_id = previous_workspace

        self.addCleanup(restore)
        bank_v2_support.prepare_plugins_dir(plugins_dir)
        bank_v2_support.install()
        engine_path = bank_v2_support.engine_db_path()
        bank_v2_support.uninstall()
        engine_path.unlink(missing_ok=True)

        con = sqlite3.connect(engine_path)
        try:
            con.execute("CREATE TABLE bank_questions (id TEXT PRIMARY KEY, stem TEXT NOT NULL)")
            con.execute("INSERT INTO bank_questions (id, stem) VALUES ('q_legacy_000001', '旧宽表题')")
            con.commit()
        finally:
            con.close()

        bank_v2_support.install()
        backups = list(engine_path.parent.glob(engine_path.name + ".invalid-*.bak"))
        self.assertEqual(len(backups), 1, "结构损坏必须先备份")
        items, total = bank_v2_support.list_questions(PLUGIN_ID)
        self.assertEqual(total, 0)
        self.assertEqual(items, [])
        con = sqlite3.connect(engine_path)
        try:
            self.assertEqual(
                int(con.execute("PRAGMA user_version").fetchone()[0]), 16
            )
            self.assertNotIn(
                "bank_questions",
                {row[0] for row in con.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                )},
            )
        finally:
            con.close()


class StageRelayContractTest(unittest.TestCase):
    """插件数据通道必须白名单化，且插件自报的 plugin_id 不被采信。"""

    def test_stage_relay_whitelist_and_plugin_scoping(self) -> None:
        source = stage_source()
        for method in ("bank.list", "bank.stats", "bank.get", "bank.random", "bank.create",
                       "bank.topics", "bank.topic_notes", "bank.review", "bank.update",
                       "bank.sources",
                       "basket.list", "basket.add", "basket.remove", "basket.clear"):
            self.assertIn(f'"{method}"', source)
        self.assertNotIn('payload.plugin_id', source)
        self.assertIn("/api/bank/plugins/\" + encodeURIComponent(pluginId)", source)
        self.assertIn('"X-JZO-Token": token', source)
        self.assertIn("RELAY_MAX_PER_WINDOW", source)
        # 一题多卷的 sources 只放行关系字段，宿主要把契约外的键挡在库外
        self.assertIn("function sourceList(", source)
        self.assertIn('clean[field] = value.trim().slice(0, SOURCE_FIELD_LIMITS[field])', source)

    def test_bank_create_is_scoped_and_permission_checked(self) -> None:
        source = stage_source()
        # 写入目标不再写死官方库：宿主只认底座解析出的活跃 provider
        self.assertNotIn("BANK_PROVIDER_DEFAULT", source,
                         "插件 id 不许再写进宿主运行时")
        self.assertIn("bankProviderBase()", source)
        self.assertNotIn("CANONICAL_BANK_ID", source, "宿主里不该再有写死的公共题库常量")
        self.assertIn('permissions.indexOf("questions:write")', source)
        self.assertIn('emit("system.question_updated"', source)

    def test_three_end_editing_protocol(self) -> None:
        """三端分离：存储端/输出端只读，改题一律经 system.open_editor 跳录题端。"""
        source = stage_source()
        self.assertIn('"system.open_editor"', source)
        self.assertIn('"system.return_from_editor"', source)
        self.assertNotIn("EDITOR_PLUGIN_ID", source,
                         "录题端身份只认 question.edit 能力")
        self.assertIn("function isEditorPluginId(", source)
        # 公共真题库的只读通道也归到 canonical，录题端才不会查自己的空库
        self.assertIn("var sharedBase = ", source)
        for channel in ('sharedBase + "/review?', 'sharedBase + "/questions/', 'sharedBase + "/topics'):
            self.assertIn(channel, source)
        # 题库三合一（4.0.0，撤销 #SPLIT-03 的纯后台断言）：引擎、字典、看板同包，
        # 看板即入口，改题仍一律发 system.open_editor 跳录题端。
        bank_manifest = manifests.load_manifest(PLUGIN_SOURCE_DIR / "org.jiuzhang.bank-engine")
        self.assertEqual(bank_manifest["permissions"], ["questions:read", "questions:write"])
        self.assertFalse(bank_manifest.get("headless", False))
        self.assertTrue(bank_manifest["slots"])
        self.assertIn("entry", bank_manifest)
        for plugin in ("org.jiuzhang.paper-gen", "org.jiuzhang.handout"):
            js = plugin_bundle(plugin)
            self.assertIn("system.question_updated", js, plugin)


if __name__ == "__main__":
    unittest.main()
