"""静态资源新鲜度与缓存契约：刷新必得最新代码，重复访问走缓存不重复下载。

2026-10-31 真机回归的背景：旧脚本被浏览器启发式缓存，普通刷新后仍压回旧布局。
2026-12-24 起的策略：HTML 入口仍 ``no-store``；HTML 里 /static 的 js/css 引用由
服务端改写成当前内容哈希，哈希匹配的请求 ``immutable`` 长期缓存，没带版本号的
（插件页直引）走 ``no-cache + ETag`` 重验证，命中直接 304。文件一变哈希即变，
刷新拿到的新 HTML 指向新 URL，既不锁旧代码，又让热路径零请求零传输。

运行：``.venv/Scripts/python.exe -m unittest tests.test_static_revalidate``
"""

from __future__ import annotations

import asyncio
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MAIN = (ROOT / "app" / "main.py").read_text(encoding="utf-8")
SW = (ROOT / "static" / "sw.js").read_text(encoding="utf-8")


class StaticRevalidateTest(unittest.TestCase):
    def test_01_static_mount_serves_hashed_cache_and_etag(self) -> None:
        self.assertIn("class RevalidatingStaticFiles(StaticFiles)", MAIN)
        self.assertIn('"Cache-Control": "no-cache, no-store, must-revalidate"', MAIN)
        self.assertIn('"Cache-Control": "public, max-age=31536000, immutable"', MAIN)
        self.assertIn('"Cache-Control": "no-cache, must-revalidate"', MAIN)
        self.assertIn("NO_CACHE_HEADERS", MAIN)
        self.assertIn("RevalidatingStaticFiles(directory=settings.static_dir)", MAIN)
        self.assertIn("_asset_entry", MAIN)
        self.assertNotIn(
            'app.mount("/static", StaticFiles(',
            MAIN,
            "又挂回了默认 StaticFiles：启发式缓存会让旧脚本继续服役",
        )

    def test_02_html_pages_are_not_long_cached(self) -> None:
        for name in ("workspace.html", "index.html", "plugins.html", "settings.html"):
            at = MAIN.index('_page_response("%s")' % name)
            self.assertGreater(at, 0, f"{name} 没走自动哈希页面入口")
        self.assertIn("headers=NO_CACHE_HEADERS", MAIN)

    def test_03_service_worker_is_never_cached_and_purges_old_caches(self) -> None:
        at = MAIN.index("/sw.js")
        self.assertIn("NO_CACHE_HEADERS", MAIN[at:at + 900])
        self.assertIn("caches.delete", SW, "旧 SW 留下的 Cache Storage 必须清空")
        self.assertIn('cache: "no-store"', SW, "同源导航与脚本样式必须绕过 HTTP 缓存")

    def test_04_page_rewrites_static_versions_to_content_hash(self) -> None:
        from app.core.config import settings
        from app.main import _asset_entry, _render_page

        html = _render_page("workspace.html").decode("utf-8")
        refs = re.findall(r"/static/js/([A-Za-z0-9_.-]+\.js)\?v=([0-9a-f]{12})", html)
        self.assertTrue(refs, "工作台页面必须带内容哈希版本")
        for name, digest in refs:
            self.assertEqual(digest, _asset_entry(settings.static_dir / "js" / name)[1],
                             f"{name} 的 ?v= 与内容哈希不一致")
        self.assertNotIn("/static/vendor/mathjax/", html,
                         "工作台宿主不用 MathJax，重脚本不许再阻塞首页")

    def test_05_versioned_immutable_and_unversioned_304(self) -> None:
        from app.core.config import settings
        from app.main import RevalidatingStaticFiles, _asset_entry

        static = RevalidatingStaticFiles(directory=settings.static_dir)
        digest = _asset_entry(settings.static_dir / "js" / "http.js")[1]

        async def probe():
            empty = {"method": "GET", "query_string": b"", "headers": []}
            plain = await static.get_response("js/http.js", empty)
            fresh = await static.get_response(
                "js/http.js", {"method": "GET", "query_string": ("v=" + digest).encode(),
                               "headers": []})
            stale = await static.get_response(
                "js/http.js", {"method": "GET", "query_string": b"v=deadbeef0000",
                               "headers": []})
            etag = plain.headers["etag"].encode("latin-1")
            cached = await static.get_response(
                "js/http.js", {"method": "GET", "query_string": b"",
                               "headers": [(b"if-none-match", etag)]})
            return plain, fresh, stale, cached

        plain, fresh, stale, cached = asyncio.run(probe())
        self.assertEqual(plain.status_code, 200)
        self.assertEqual(plain.headers["cache-control"], "no-cache, must-revalidate")
        self.assertEqual(fresh.headers["cache-control"],
                         "public, max-age=31536000, immutable")
        self.assertTrue(fresh.headers["etag"])
        self.assertIn("no-store", stale.headers["cache-control"],
                      "旧哈希不能拿到可缓存的新内容")
        self.assertEqual(cached.status_code, 304)
        self.assertFalse(cached.body)


if __name__ == "__main__":
    unittest.main()
