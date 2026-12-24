"""讲题台会话/批注存储端点（/api/lecture-sessions）与插件契约测试。

钉住：
1. 按工作区落 ``data/workspaces/<id>/lecture_sessions.toml``（TOML，不是 JSON）；
2. 读写往返保真：会话顺序、题目/知识点项、批注笔迹坐标与粗细；
3. 非法形状 400（未知字段、坏 id、重复 key、超上限、坏笔迹）；
4. 写接口必须挂写令牌，读接口不需要；
5. 宿主转发表、舞台装配、工作区脚本加载把 lecture.* / bank.search 接上；
6. 讲题台清单（plugin.toml）能被底座 validate_plugin 收下，命令契约齐全且与 plugins.json 一致。

运行：``.venv/Scripts/python.exe -m unittest tests.test_lecture_sessions_api``
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi import HTTPException

from app.api import lecture_sessions as api
from app.core.config import plugin_source_root
from app.core.plugins.contract import manifests
from app.core.plugins.registry import validate_plugin

ROOT = Path(__file__).resolve().parents[1]
PLUGIN_SOURCE_DIR = plugin_source_root() or (ROOT / "plugins")

SAMPLE_DOCUMENT = {
    "active_key": "paper:p_demo",
    "sessions": [
        {
            "key": "paper:p_demo",
            "title": "期中讲评",
            "source": "paper",
            "source_id": "p_demo",
            "updated_at": "2026-12-24T10:00:00.000Z",
            "items": [
                {"kind": "question", "question_id": "q_aaaaaaaa", "number": 1,
                 "section": "选择题", "score": 5, "note": "先看图"},
                {"kind": "knowledge", "point_id": "tp_kx12345678", "title": "二次函数",
                 "example_ids": ["q_aaaaaaaa", "q_bbbbbbbb"], "note": "重点"},
            ],
        },
        {
            "key": "handout:h_001",
            "title": "讲义串讲",
            "source": "handout",
            "source_id": "h_001",
            "updated_at": "2026-12-24T11:00:00.000Z",
            "items": [
                {"kind": "question", "question_id": "q_bbbbbbbb", "number": 1,
                 "section": "", "score": 0, "note": ""},
            ],
        },
    ],
    "annotations": [
        {
            "source": "paper",
            "source_id": "p_demo",
            "item_key": "q:q_aaaaaaaa",
            "strokes": [
                {"color": "#1f6feb", "width": 4.5, "erase": False,
                 "points": [[0.1, 0.2], [0.3, 0.35], [0.5, 0.5]]},
            ],
        },
        {
            "source": "paper",
            "source_id": "p_demo",
            "item_key": "k:tp_kx12345678",
            "strokes": [
                {"color": "#a63b2b", "width": 2, "erase": False,
                 "points": [[0.9, 0.1]]},
            ],
        },
    ],
}


class LectureSessionsApiTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ws_dir = Path(self.tmp.name) / "workspaces" / "default"
        patches = [
            mock.patch.object(api, "current_workspace_id", lambda: "default"),
            mock.patch.object(
                api, "workspace_storage_dir",
                lambda wid: Path(self.tmp.name) / "workspaces" / wid,
            ),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    def test_01_empty_store_returns_defaults(self) -> None:
        doc = api._load_document()
        self.assertEqual(doc, {"version": 1, "active_key": "", "sessions": [],
                               "annotations": []})

    def test_02_round_trip_preserves_sessions_items_and_strokes(self) -> None:
        saved = api.write_lecture_sessions(SAMPLE_DOCUMENT)
        path = self.ws_dir / "lecture_sessions.toml"
        self.assertTrue(path.is_file(), "必须落 TOML 工作区文件")
        self.assertFalse((self.ws_dir / "lecture_sessions.json").exists(),
                         "禁止另存 JSON")
        raw = path.read_text(encoding="utf-8")
        for marker in ("[[sessions]]", "[[items]]", "[[annotations]]", "[[strokes]]"):
            self.assertIn(marker, raw, "平铺数组表缺失：" + marker)

        self.assertEqual(saved["version"], 1)
        self.assertEqual(saved["active_key"], "paper:p_demo")
        self.assertEqual([row["key"] for row in saved["sessions"]],
                         ["paper:p_demo", "handout:h_001"])
        first = saved["sessions"][0]
        self.assertEqual(first["title"], "期中讲评")
        self.assertEqual([item["kind"] for item in first["items"]], ["question", "knowledge"])
        self.assertEqual(first["items"][0]["question_id"], "q_aaaaaaaa")
        self.assertEqual(first["items"][0]["score"], 5)
        self.assertEqual(first["items"][0]["note"], "先看图")
        self.assertEqual(first["items"][1]["point_id"], "tp_kx12345678")
        self.assertEqual(first["items"][1]["title"], "二次函数")
        self.assertEqual(first["items"][1]["example_ids"], ["q_aaaaaaaa", "q_bbbbbbbb"])
        self.assertEqual(saved["sessions"][1]["items"][0]["question_id"], "q_bbbbbbbb")

        self.assertEqual(len(saved["annotations"]), 2)
        first_ann = saved["annotations"][0]
        self.assertEqual(first_ann["key"], "paper|p_demo|q:q_aaaaaaaa")
        self.assertEqual(first_ann["source"], "paper")
        self.assertEqual(first_ann["source_id"], "p_demo")
        self.assertEqual(first_ann["item_key"], "q:q_aaaaaaaa")
        stroke = first_ann["strokes"][0]
        self.assertEqual(stroke["color"], "#1f6feb")
        self.assertEqual(stroke["width"], 4.5)
        self.assertIs(stroke["erase"], False)
        self.assertEqual(stroke["points"], [[0.1, 0.2], [0.3, 0.35], [0.5, 0.5]])
        self.assertEqual(saved["annotations"][1]["key"], "paper|p_demo|k:tp_kx12345678")

        loaded = api._load_document()
        self.assertEqual(loaded, saved, "落盘后再读回必须逐字段一致")

    def test_03_annotation_key_must_match_canonical_when_given(self) -> None:
        payload = {
            "sessions": [], "annotations": [{
                "key": "wrong-key", "source": "paper", "source_id": "p1",
                "item_key": "q:q_aaaaaaaa", "strokes": [],
            }],
        }
        with self.assertRaises(HTTPException) as ctx:
            api.write_lecture_sessions(payload)
        self.assertEqual(ctx.exception.status_code, 400)

    def test_04_rejects_bad_shapes(self) -> None:
        bad_payloads = [
            {"sessions": "nope"},
            {"sessions": [{"key": "a", "title": "t", "source": "paper", "items": []}]},
            {"sessions": [{"key": "a", "title": "t", "source": "evil",
                           "items": [{"kind": "question", "question_id": "q_aaaaaaaa"}]}]},
            {"sessions": [{"key": "a", "title": "t", "source": "paper",
                           "items": [{"kind": "question", "question_id": "bad_id"}]}]},
            {"sessions": [{"key": "a", "title": "t", "source": "paper",
                           "items": [{"kind": "question", "question_id": "q_aaaaaaaa",
                                      "evil": 1}]}]},
            {"sessions": [{"key": "a", "title": "t", "source": "paper",
                           "items": [{"kind": "knowledge", "title": ""}]}]},
            {"sessions": [{"key": "a", "title": "t", "source": "paper",
                           "items": [{"kind": "knowledge", "title": "k",
                                      "example_ids": ["bad"]}]}]},
            {"sessions": [{"key": "a", "title": "t", "source": "paper",
                           "items": [{"kind": "question", "question_id": "q_aaaaaaaa",
                                      "score": -1}]}]},
            {"sessions": [
                {"key": "a", "title": "t", "source": "paper",
                 "items": [{"kind": "question", "question_id": "q_aaaaaaaa"}]},
                {"key": "a", "title": "t2", "source": "paper",
                 "items": [{"kind": "question", "question_id": "q_bbbbbbbb"}]},
            ]},
            {"sessions": [], "unknown": 1},
            {"sessions": [], "annotations": [{
                "source": "paper", "source_id": "p1", "item_key": "q:q_aaaaaaaa",
                "strokes": [{"color": "red", "width": 3, "points": [[0, 0]]}],
            }]},
            {"sessions": [], "annotations": [{
                "source": "paper", "source_id": "p1", "item_key": "q:q_aaaaaaaa",
                "strokes": [{"color": "#a63b2b", "width": 99, "points": [[0, 0]]}],
            }]},
            {"sessions": [], "annotations": [{
                "source": "paper", "source_id": "p1", "item_key": "q:q_aaaaaaaa",
                "strokes": [{"color": "#a63b2b", "width": 3, "points": []}],
            }]},
            {"sessions": [], "annotations": [{
                "source": "paper", "source_id": "p1", "item_key": "q:q_aaaaaaaa",
                "strokes": [{"color": "#a63b2b", "width": 3, "points": [["x", 0]]}],
            }]},
            {"sessions": [], "annotations": [{
                "source": "paper", "source_id": "p1", "item_key": "q:q_aaaaaaaa",
                "strokes": [{"color": "#a63b2b", "width": 3, "points": [[0, 0]], "evil": 1}],
            }]},
            {"sessions": [], "annotations": [{
                "source": "evil", "source_id": "p1", "item_key": "q:q_aaaaaaaa",
                "strokes": [],
            }]},
            {"sessions": [], "annotations": [{
                "source": "paper", "source_id": "p1", "item_key": "",
                "strokes": [],
            }]},
        ]
        for payload in bad_payloads:
            with self.subTest(payload=str(payload)[:80]):
                with self.assertRaises(HTTPException) as ctx:
                    api.write_lecture_sessions(payload)
                self.assertEqual(ctx.exception.status_code, 400)

    def test_05_limits_are_enforced(self) -> None:
        too_many_sessions = [
            {"key": f"s{index}", "title": "t", "source": "demo",
             "items": [{"kind": "question", "question_id": "q_aaaaaaaa"}]}
            for index in range(api.MAX_SESSIONS + 1)
        ]
        with self.assertRaises(HTTPException):
            api.write_lecture_sessions({"sessions": too_many_sessions})
        too_many_points = [[0.5, 0.5] for _ in range(api.MAX_POINTS + 1)]
        with self.assertRaises(HTTPException):
            api.write_lecture_sessions({
                "sessions": [],
                "annotations": [{
                    "source": "demo", "source_id": "", "item_key": "q:q_aaaaaaaa",
                    "strokes": [{"color": "#a63b2b", "width": 3, "points": too_many_points}],
                }],
            })

    def test_06_coordinates_are_clamped_and_points_rounded(self) -> None:
        saved = api.write_lecture_sessions({
            "sessions": [],
            "annotations": [{
                "source": "demo", "source_id": "", "item_key": "q:q_aaaaaaaa",
                "strokes": [{"color": "#a63b2b", "width": 3,
                             "points": [[-1, 2], [0.123456, 0.987654]]}],
            }],
        })
        points = saved["annotations"][0]["strokes"][0]["points"]
        self.assertEqual(points, [[0.0, 1.0], [0.1235, 0.9877]])

    def test_07_write_route_requires_token_dependency(self) -> None:
        source = (ROOT / "app" / "api" / "lecture_sessions.py").read_text(encoding="utf-8")
        self.assertIn("dependencies=[Depends(require_write_token)]", source)
        self.assertIn("/api/lecture-sessions", source)
        self.assertNotIn("localStorage", source)
        main = (ROOT / "app" / "main.py").read_text(encoding="utf-8")
        self.assertIn("from app.api.lecture_sessions import router as lecture_sessions_router", main)
        self.assertIn("app.include_router(lecture_sessions_router)", main)

    def test_08_host_relay_wired(self) -> None:
        command = (ROOT / "static" / "js" / "stage_command.js").read_text(encoding="utf-8")
        self.assertIn('"lecture.sessions_load", "lecture.sessions_save"', command)
        self.assertIn('"bank.search"', command)
        stage = (ROOT / "static" / "js" / "stage.js").read_text(encoding="utf-8")
        self.assertIn("stageRelayLecture.relayLecture", stage)
        self.assertIn("relayPaper, relayLecture", stage)
        relay = (ROOT / "static" / "js" / "stage_relay_lecture.js").read_text(encoding="utf-8")
        self.assertIn("/api/lecture-sessions", relay)
        self.assertIn("withWriteToken", relay)
        self.assertIn("SAVE_MAX_CHARS", relay)
        self.assertIn("512 * 1024", relay)
        html = (ROOT / "static" / "workspace.html").read_text(encoding="utf-8")
        self.assertIn("stage_relay_lecture.js", html)
        self.assertLess(html.index("stage_relay_lecture.js"), html.index("/static/js/stage.js"))

    def test_09_public_bank_search_relay_uses_shared_provider(self) -> None:
        bank = (ROOT / "static" / "js" / "stage_relay_bank.js").read_text(encoding="utf-8")
        self.assertIn('method === "bank.search"', bank)
        start = bank.index('method === "bank.search"')
        segment = bank[start:start + 1200]
        self.assertIn('sharedBase + "/questions?"', segment,
                      "公共检索必须走活跃 provider 的 sharedBase，不能借用页签自有库")
        self.assertNotIn("withWriteToken", segment, "公共检索只读，不得挂写令牌")


class LecturePluginContractTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.plugin_dir = PLUGIN_SOURCE_DIR / "org.jiuzhang.lecture"
        manifest_path = manifests.manifest_path(cls.plugin_dir)
        if manifest_path is None:
            raise AssertionError("讲题台插件源码不在场：" + str(cls.plugin_dir))
        cls.manifest = manifests.load_manifest(cls.plugin_dir)
        cls.issues: list[dict] = []
        cls.info = validate_plugin(cls.plugin_dir, cls.manifest, cls.issues)

    def test_01_manifest_passes_host_contract(self) -> None:
        info = self.info
        self.assertEqual(info["id"], "org.jiuzhang.lecture")
        self.assertEqual(info["name"], "讲题台")
        self.assertEqual(info["version"], "0.1.0")
        self.assertEqual(info["api_version"], "1.0")
        self.assertEqual(info["kind"], "tool")
        self.assertEqual(info["license"], "AGPL-3.0-only")
        self.assertEqual(self.manifest["author"], "九章算子")
        self.assertIn("stage.center", info["slots"])
        self.assertEqual(info["stage"]["region"], "center")
        self.assertEqual(info["stage"]["mode"], "takeover")
        self.assertEqual(info["stage"]["title"], "讲题台")
        self.assertIs(info["stage"]["singleton"], True)
        self.assertIn("questions:read", info["permissions"])
        self.assertIn("question.render", info["capabilities"])
        self.assertEqual(info["bus"], {"subscribe": [], "publish": ["region.dock"]})
        self.assertEqual(self.issues, [], "命令声明不得有被丢弃的条目")
        self.assertEqual(self.manifest["min_host_version"], "1.3.0")

    def test_02_start_lecture_command_schema_is_sealed_and_complete(self) -> None:
        commands = self.info["commands"]
        self.assertEqual([item["id"] for item in commands],
                         ["org.jiuzhang.action.view.start_lecture"])
        command = commands[0]
        self.assertEqual(command["title"], "开始讲题")
        self.assertIs(command["requires_user"], False)
        self.assertTrue(command["description"])
        self.assertTrue(command["returns"])
        self.assertLessEqual(len(command["description"]), 160)
        self.assertLessEqual(len(command["returns"]), 240)

        schema = command["params_schema"]
        self.assertEqual(schema["type"], "object")
        self.assertIs(schema["additionalProperties"], False)
        self.assertEqual(schema["required"], ["items"])
        top_props = schema["properties"]
        self.assertEqual(set(top_props), {"title", "source", "source_id", "items"})
        self.assertEqual(top_props["source"]["enum"],
                         ["paper", "handout", "bank", "pending", "demo"])
        items_schema = top_props["items"]
        self.assertEqual(items_schema["type"], "array")
        self.assertEqual(items_schema["minItems"], 1)
        self.assertEqual(items_schema["maxItems"], 200)
        item_schema = items_schema["items"]
        self.assertEqual(item_schema["type"], "object")
        self.assertIs(item_schema["additionalProperties"], False)
        props = item_schema["properties"]
        self.assertEqual(
            set(props),
            {"kind", "question_id", "number", "section", "score", "note",
             "point_id", "title", "example_ids"},
            "清单项的每个键都必须在 params_schema 里显式允许",
        )
        self.assertEqual(props["kind"]["enum"], ["question", "knowledge"])
        self.assertEqual(props["example_ids"]["type"], "array")
        self.assertEqual(props["example_ids"]["items"]["type"], "string")
        self.assertEqual(props["number"]["type"], "integer")
        self.assertEqual(props["score"]["type"], "number")

    def test_03_plugin_bundle_implements_command_and_stays_sandboxed(self) -> None:
        dist = self.plugin_dir / "dist"
        bundle = "\n".join(
            path.read_text(encoding="utf-8") for path in sorted(dist.glob("*.js"))
        )
        self.assertIn('commandId === "org.jiuzhang.action.view.start_lecture"', bundle)
        self.assertIn("plugin.activate", bundle)
        self.assertIn("command.execute", bundle)
        self.assertIn("lecture.sessions_load", bundle)
        self.assertIn("lecture.sessions_save", bundle)
        for forbidden in ("fetch(", "parent.document", "localStorage"):
            self.assertNotIn(forbidden, bundle, "插件侧三查必须为 0：" + forbidden)

    def test_04_plugins_index_matches_manifest(self) -> None:
        index_path = PLUGIN_SOURCE_DIR.parent / "plugins.json"
        index = json.loads(index_path.read_text(encoding="utf-8"))
        entry = next(item for item in index["entries"] if item.get("id") == "org.jiuzhang.lecture")
        self.assertEqual(entry["name"], "讲题台")
        self.assertEqual(entry["version"], self.info["version"])
        self.assertEqual(entry["min_host_version"], self.manifest["min_host_version"])
        self.assertEqual(entry["kind"], self.manifest["kind"])
        self.assertTrue(entry.get("description"))
        self.assertTrue(entry.get("changelog"))
        self.assertTrue(entry["zip_url"].endswith("/org.jiuzhang.lecture.zip"))
        readme = (self.plugin_dir / "README.md").read_text(encoding="utf-8")
        self.assertIn("重启", readme, "README 必须说明新后端路由需重启底座才加载")

    def test_05_no_backend_directory_without_declaration(self) -> None:
        self.assertFalse((self.plugin_dir / "backend").exists(),
                         "本插件只走宿主中继，不应出现未声明的 backend/ 目录")
        self.assertTrue((self.plugin_dir / "LICENSE").is_file())


if __name__ == "__main__":
    unittest.main()
