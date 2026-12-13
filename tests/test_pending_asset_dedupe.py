"""配图按内容去重：同一份切图只落一个文件，复用不改旧引用，并发不写两份。

判据（军令·中转站配图去重）：
- 同一张图切两次 → 池子里只有一个 pimg_ 文件，两道题的 uri 指向同一份；
- 文件名由内容指纹算出，同内容再来一次直接复用，旧引用一个字符都不改；
- 并发写同一份内容 → 磁盘上仍只有一份（os.replace 原子收敛）；
- 老版本随机名落下的同内容文件也能认出来复用，不因升级再多一份；
- 删除按引用收：还有题引着就留着，谁都不用了才真删；共享的那份入库只复制不搬走。

运行：.venv/Scripts/python.exe -m unittest tests.test_pending_asset_dedupe
"""

from __future__ import annotations

try:  # 录题后端已迁入插件：把模块名挂回历史路径供断言复用
    from tests import editor_v2_support  # noqa: F401
except ModuleNotFoundError:  # 直接按脚本路径运行时补一次仓库根
    import sys as _sys, pathlib as _path
    _sys.path.insert(0, str(_path.Path(__file__).resolve().parents[1]))
    from tests import editor_v2_support  # noqa: F401

import base64
import hashlib
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.config import plugin_source_root  # noqa: E402

PLUGIN_SOURCE_DIR = plugin_source_root() or (ROOT / "plugins")

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGNgYGBgAAAABQAB"
    "pfZFQAAAAABJRU5ErkJggg=="
)
PNG_OTHER = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGP4z8DwHwAFAAH/"
    "iZk9HQAAAABJRU5ErkJggg=="
)


def _asset(image_id: str) -> dict:
    return {"id": image_id,
            "data_url": "data:image/png;base64," + base64.b64encode(PNG).decode()}


def _doc(stem: str, image_id: str = "") -> dict:
    document = {
        "type": "single_choice",
        "stem": stem,
        "difficulty": "L2",
        "options": [
            {"key": "A", "content": "$1$"},
            {"key": "B", "content": "$2$"},
            {"key": "C", "content": "$3$"},
            {"key": "D", "content": "$4$"},
        ],
        "answer": {"kind": "choice", "choice_keys": ["A"], "final": "A"},
        "solution": "由 $x^2-5x+6=0$ 得 $x=2$ 或 $x=3$，共两个零点。",
    }
    if image_id:
        document["images"] = [{"id": image_id, "role": "stem",
                               "uri": "/static/uploads/" + image_id + ".png"}]
    return document


class AssetDedupeCase(unittest.TestCase):
    """隔离临时工作区；后台初查线程按名 join，Windows 上不抢 SQLite 句柄。"""

    def setUp(self) -> None:
        from app.core.pending import assets
        from app.core.pending import db
        from app.core.pending import service
        from app.core.config import settings

        self.assets = assets
        self.db = db
        self.service = service
        self.settings = settings
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self._saved = (os.environ.get("JZO_DATA_DIR"), os.environ.get("JZO_PLUGINS_DIR"),
                       os.environ.get("JZO_POOL_ADMIT_DISABLED"), settings.workspace_id)
        os.environ["JZO_DATA_DIR"] = self.tmp.name
        os.environ["JZO_PLUGINS_DIR"] = str(PLUGIN_SOURCE_DIR)
        os.environ["JZO_POOL_ADMIT_DISABLED"] = "1"
        settings.workspace_id = None
        self.addCleanup(self._restore_env)
        self.addCleanup(self._settle_dedupe_threads)

    def _restore_env(self) -> None:
        for key, value in zip(("JZO_DATA_DIR", "JZO_PLUGINS_DIR",
                               "JZO_POOL_ADMIT_DISABLED"), self._saved[:3]):
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self.settings.workspace_id = self._saved[3]

    def _settle_dedupe_threads(self, timeout: float = 20.0) -> None:
        stragglers = [t for t in threading.enumerate()
                      if getattr(t, "name", "") == "jzo-dedupe-warm"]
        deadline = time.monotonic() + timeout
        for thread in stragglers:
            thread.join(max(0.1, deadline - time.monotonic()))

    # ---------- 夹具 ----------

    def _files(self) -> list[str]:
        return sorted(path.name for path in
                      Path(self.tmp.name, "pending_assets").glob("pimg_*"))

    def _insert_question(self, pending_id: str, name: str,
                         batch_id: str = "B-001") -> None:
        """只写「这一条引用这张图」所需的最小行：判的是引用，不是题目内容。"""
        document = {"images": [{"id": "img_probe", "role": "stem",
                                "uri": "/static/pending/" + name}]}
        con = self.db.connect()
        try:
            con.execute(
                "INSERT INTO pending_questions (id, batch_id, doc_json, assets_json,"
                " origin, page_no, created_at, updated_at, seq)"
                " VALUES (?, ?, ?, ?, '', 1, 't', 't', 0)",
                (pending_id, batch_id, json.dumps(document),
                 json.dumps([{"name": name}])))
            con.commit()
        finally:
            con.close()

    def _delete_question(self, pending_id: str) -> None:
        con = self.db.connect()
        try:
            con.execute("DELETE FROM pending_questions WHERE id = ?", (pending_id,))
            con.commit()
        finally:
            con.close()

    # ---------- 写入路径：内容寻址 ----------

    def test_01_same_bytes_twice_write_one_file(self) -> None:
        """同一张图切两次：文件名一样、磁盘上只有一份。"""
        first = self.assets.write_pending_asset(PNG, "image/png")
        second = self.assets.write_pending_asset(PNG, "image/png")
        expected = "pimg_" + hashlib.sha256(PNG).hexdigest()[:16] + ".png"
        self.assertEqual(first, expected, "文件名由内容指纹算出")
        self.assertEqual(first, second, "同内容复用同一个文件名")
        self.assertEqual(self._files(), [first])

    def test_02_different_bytes_get_different_files(self) -> None:
        first = self.assets.write_pending_asset(PNG, "image/png")
        second = self.assets.write_pending_asset(PNG_OTHER, "image/png")
        self.assertNotEqual(first, second)
        self.assertEqual(len(self._files()), 2)

    def test_03_legacy_random_name_is_reused(self) -> None:
        """老版本随机名落下的同内容文件要能认出来，升级后不再多一份。"""
        legacy = "pimg_" + "a" * 16 + ".png"
        root = Path(self.tmp.name, "pending_assets")
        root.mkdir(parents=True, exist_ok=True)
        (root / legacy).write_bytes(PNG)
        name = self.assets.write_pending_asset(PNG, "image/png")
        self.assertEqual(name, legacy)
        self.assertEqual(self._files(), [legacy])

    def test_04_concurrent_writes_keep_one_file(self) -> None:
        """并发写同一份内容：不写两份，所有调用拿到同一个名字。"""
        barrier = threading.Barrier(8)
        results: list[str] = []
        errors: list[BaseException] = []

        def worker() -> None:
            try:
                barrier.wait(timeout=10)
                results.append(self.assets.write_pending_asset(PNG, "image/png"))
            except BaseException as error:  # noqa: BLE001 - 线程里的错要带回来
                errors.append(error)

        threads = [threading.Thread(target=worker) for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(30)
        self.assertEqual(errors, [])
        self.assertEqual(len(results), 8)
        self.assertEqual(len(set(results)), 1, results)
        self.assertEqual(self._files(), [results[0]])
        self.assertEqual((Path(self.tmp.name, "pending_assets") / results[0]).read_bytes(),
                         PNG)

    # ---------- 两道题同一张图 ----------

    def test_05_two_cuts_of_one_image_share_one_file(self) -> None:
        """真实写入路径：两道题各切一次同一张图 → 一个文件、一个 uri。"""
        saved = self.service.save_draft([
            {"question": _doc("第一题：$x+1=2$。（　　）。", "img_one"),
             "assets": [_asset("img_one")]},
            {"question": _doc("第二题：$x+2=3$。（　　）。", "img_two"),
             "assets": [_asset("img_two")]},
        ])
        self.assertEqual(len(saved["saved_ids"]), 2)
        names = [asset["name"] for entry in saved["saved_assets"]
                 for asset in entry["assets"]]
        self.assertEqual(len(names), 2)
        self.assertEqual(len(set(names)), 1, names)
        self.assertEqual(len(self._files()), 1)
        listing = self.service.list_batch_questions(saved["batch_id"])
        uris = [item["question"]["images"][0]["uri"] for item in listing["items"]]
        self.assertEqual(len(set(uris)), 1, uris)
        self.assertTrue((Path(self.tmp.name, "pending_assets") / names[0]).is_file())

    # ---------- 引用保护：删除与搬走 ----------

    def test_06_drop_keeps_file_still_referenced(self) -> None:
        """还有题引着就不删；最后一道引用没了才真删。"""
        name = self.assets.write_pending_asset(PNG, "image/png")
        self._insert_question("p_aaaaaaaaaaaaaaaa", name)
        self._insert_question("p_bbbbbbbbbbbbbbbb", name)
        self.assertEqual(self.assets.drop_assets([{"name": name}]), [])
        self.assertTrue(self.assets.asset_path(name).is_file(), "两道题还在引，不许删")
        self._delete_question("p_aaaaaaaaaaaaaaaa")
        self.assets.drop_assets([{"name": name}])
        self.assertTrue(self.assets.asset_path(name).is_file(), "只剩一道也是引用")
        self._delete_question("p_bbbbbbbbbbbbbbbb")
        self.assets.drop_assets([{"name": name}])
        self.assertFalse(self.assets.asset_path(name).is_file(), "没人引了才真删")

    def test_07_move_copies_when_another_question_still_uses_it(self) -> None:
        """共享的那份入库只复制：另一道题的 uri 不许断；最后一份才搬走。"""
        name = self.assets.write_pending_asset(PNG, "image/png")
        self._insert_question("p_aaaaaaaaaaaaaaaa", name)
        self._insert_question("p_bbbbbbbbbbbbbbbb", name)
        uploads = Path(self.settings.uploads_dir)
        uri = "/static/pending/" + name

        mapping = self.assets.move_assets_to_uploads([{"name": name}],
                                                     "p_aaaaaaaaaaaaaaaa")
        self.assertIn(uri, mapping)
        first_upload = uploads / mapping[uri].rsplit("/", 1)[1]
        self.assertTrue(first_upload.is_file())
        self.assertTrue(self.assets.asset_path(name).is_file(),
                        "另一道题还要读这一份，搬走就成死链")
        self.assets.restore_assets(mapping)
        self.assertFalse(first_upload.exists(), "写库失败只撤本次复制的那一份")
        self.assertTrue(self.assets.asset_path(name).is_file())

        self._delete_question("p_aaaaaaaaaaaaaaaa")
        mapping = self.assets.move_assets_to_uploads([{"name": name}],
                                                     "p_bbbbbbbbbbbbbbbb")
        second_upload = uploads / mapping[uri].rsplit("/", 1)[1]
        self.assertTrue(second_upload.is_file())
        self.assertFalse(self.assets.asset_path(name).is_file(), "最后一道入库才真搬走")

    def test_08_upload_collision_gets_its_own_name(self) -> None:
        """主库已有同名图（同内容）时另起名字：回滚只撤得掉本次这一份。"""
        name = self.assets.write_pending_asset(PNG, "image/png")
        self._insert_question("p_aaaaaaaaaaaaaaaa", name)
        uploads = Path(self.settings.uploads_dir)
        uploads.mkdir(parents=True, exist_ok=True)
        base = "img_" + name[len("pimg_"):]
        (uploads / base).write_bytes(PNG)
        uri = "/static/pending/" + name

        mapping = self.assets.move_assets_to_uploads([{"name": name}],
                                                     "p_aaaaaaaaaaaaaaaa")
        moved = uploads / mapping[uri].rsplit("/", 1)[1]
        self.assertNotEqual(moved.name, base)
        self.assertTrue(moved.is_file())
        self.assertTrue((uploads / base).is_file(), "已有的那份一个字节不动")
        self.assets.restore_assets(mapping)
        self.assertFalse(moved.exists(), "回滚只删本次搬进来的那一份")
        self.assertTrue((uploads / base).is_file())

    def test_09_rewrite_asset_uris_reaches_solution_text(self) -> None:
        """入库换地址时，解析正文里的 Markdown 图引用也要跟着换。"""
        old_uri = "/static/pending/pimg_aaaaaaaaaaaaaaaa.png"
        new_uri = "/static/uploads/img_aaaaaaaaaaaaaaaa.png"
        document = {
            "images": [{"id": "img_sol", "role": "solution", "uri": old_uri}],
            "solution": "![](%s)由题意可得。" % old_uri,
        }
        self.assets.rewrite_asset_uris(document, {old_uri: new_uri})
        self.assertEqual(document["images"][0]["uri"], new_uri)
        self.assertEqual(document["solution"], "![](%s)由题意可得。" % new_uri)


if __name__ == "__main__":
    unittest.main()
