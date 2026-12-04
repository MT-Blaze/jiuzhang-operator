"""底座版本护栏：插件索引要求的最低底座，不许高于本机底座。

背景（2026-12-04）：题目契约为 3.0，底座由 1.2.3 升 1.3.0，题库 5.0.0 与录题
工作台 2.28.0 的 min_host_version 同步提到 1.3.0。版本号散在 app/__init__.py、
各插件 plugin.toml 与 plugins.json 三处，升版漏改一处就会出现「索引说插件要
1.3.0、底座还是 1.2.3」的半坏状态。本测试把两件事钉死：

1. plugins.json 每个条目的 min_host_version 不大于底座 __version__（语义化比较），
   失败时点名是哪个插件、差多少；
2. 每个本地插件的 version / min_host_version 与 plugins.json 发布条目逐字相等，
   漏改任何一侧立即红。

插件源码与索引住在兄弟仓库（../jiuzhang-plugins），不存在的机器直接跳过。

运行：.venv/Scripts/python.exe -m unittest tests.test_host_version_guard
"""

from __future__ import annotations

import sys as _sys
from pathlib import Path as _path

_sys.path.insert(0, str(_path(__file__).resolve().parents[1]))

import unittest
from pathlib import Path

from app import __version__
from app.core import wire
from app.core.config import plugin_source_root
from app.core.plugins.contract import manifests
from app.core.plugins.lifecycle.update import compare_versions, parse_version

ROOT = Path(__file__).resolve().parents[1]
PLUGIN_SOURCE_DIR = plugin_source_root() or (ROOT / "plugins")
INDEX_FILE = PLUGIN_SOURCE_DIR.parent / "plugins.json"
NL = chr(10)


def _gap(required: str, host: str) -> str:
    """底座还差多少才够 required：逐段相减，写成人能读的 0.1.0 形式。"""
    need, have = parse_version(required), parse_version(host)
    if need is None or have is None:
        return "版本号无法比较"
    return ".".join(str(max(0, a - b)) for a, b in zip(need[:3], have[:3]))


class PluginHostVersionGuardTest(unittest.TestCase):
    """索引声明的底座下限、本地清单与索引之间，两处版本必须对得上。"""

    @classmethod
    def setUpClass(cls) -> None:
        if not INDEX_FILE.is_file():
            raise unittest.SkipTest(f"找不到插件索引：{INDEX_FILE}")
        index = wire.read(INDEX_FILE)
        entries = index.get("entries") if isinstance(index, dict) else None
        cls.entries = (
            [item for item in entries if isinstance(item, dict)]
            if isinstance(entries, list) else []
        )

    def test_01_min_host_version_never_exceeds_the_base(self) -> None:
        self.assertTrue(self.entries, f"{INDEX_FILE} 没有任何插件条目")
        offenders: list[str] = []
        for entry in self.entries:
            plugin_id = str(entry.get("id") or "(缺少 id)")
            required = str(entry.get("min_host_version") or "").strip()
            if not required:
                continue  # 缺省视为不设限
            verdict = compare_versions(__version__, required)
            if verdict is None:
                offenders.append(
                    f"{plugin_id}: min_host_version 写坏（{required!r}），底座 {__version__}")
            elif verdict < 0:
                offenders.append(
                    f"{plugin_id}: 要求底座 >= {required}，当前底座 {__version__}，"
                    f"差 {_gap(required, __version__)}")
        self.assertEqual(
            offenders, [],
            "plugins.json 里有插件要求的底座版本高于当前底座（先升底座再发插件）："
            + NL + NL.join(offenders))

    def test_02_plugin_manifest_matches_published_entry(self) -> None:
        mismatches: list[str] = []
        for entry in self.entries:
            plugin_id = str(entry.get("id") or "")
            if not plugin_id:
                continue
            plugin_dir = PLUGIN_SOURCE_DIR / plugin_id
            if not (plugin_dir / "plugin.toml").is_file():
                continue  # 索引里可能有尚未落本地的条目
            manifest = manifests.load_manifest(plugin_dir)
            for field in ("version", "min_host_version"):
                published = str(entry.get(field) or "")
                local = str(manifest.get(field) or "")
                if local != published:
                    mismatches.append(
                        f"{plugin_id}.{field}: plugin.toml={local!r}，plugins.json={published!r}")
        self.assertEqual(mismatches, [],
                         "插件清单与发布索引版本不一致：" + NL + NL.join(mismatches))


if __name__ == "__main__":
    unittest.main()
