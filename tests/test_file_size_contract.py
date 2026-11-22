# -*- coding: utf-8 -*-
"""单文件体积门禁（最高铁律【500行红线】/ 军令任务四、五）：巨无霸文件一律不许存在。

PLUGIN_SPEC §2.8.1 与根 ``AGENTS.md`` 的最高铁律以 500 行为中心、上下各留 10%：
**≤450 行正常；451–550 行拉警报并排队拆；>550 行硬拦**。光写在文档里守不住：
录题插件曾经一份 plugin.js 冲到 5876 行。这个测试把红线变成机械判据，覆盖四处：

1. 发行包内的 JS 与 CSS（``plugins/*/dist``）、底座静态资源（``static/js``、``static/css``）、
   模板插件（``examples/template-plugin``）——**每份都按三档判**；
2. 插件 ``dist`` 里的每个本地 JS/CSS 都必须被 ``index.html`` 引到，写了不引等于没发货；
   底座同样：``static/js``、``static/css`` 里的每一份都得有加载页引它（HostAssetWiringTest）；
3. 按 ``create(deps)`` 拆模块后，被依赖的命名空间必须**在加载次序里排在前面**，
   否则组合根执行时 ``window.Jzo*`` 还不存在，白屏都算轻的——插件与底座两条链都钉这条；
4. 底座 Python（``app/**``）同样按三档判——拆库时留下的教训：2226 行的
   ``app/core/bank/service.py`` 让契约测试无处下手。

``LEGACY_OVER_CEILING`` 是迁移冻结台账：它只回答「哪些文件算老文件」。老文件不再拦、也不警告——
行数随功能调整可涨可落，测试只打印实测行数供看趋势；台账本身必须保留，删了下次就分不清
谁新谁老。不在台账里的文件一律按新文件对待：451–550 行只发警告（允许存在，但须排队拆），
越过 550 行直接判红，新拆出来的模块也一样。

运行：``.venv/Scripts/python.exe -m unittest tests.test_file_size_contract``
"""

from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path
from typing import NamedTuple
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]

from app.core.config import plugin_source_root  # noqa: E402

PLUGIN_SOURCE_DIR = plugin_source_root() or (ROOT / "plugins")
from app.core.plugins.contract import manifests  # noqa: E402
try:  # 证据行要能直接贴进回传单，不受 Windows 控制台默认 GBK 影响
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except (AttributeError, OSError):
    pass
HARD_CEILING = 550
WARN_AT = 450
# 开发期脚本不在发行范围里，探针本身就是要一口气跑完一条链，不套体积三档。
DEV_ONLY = ("tools",)
# 老文件名单（路径 → 冻结时实测行数，仅历史参考）。名单只加不减；老文件行数不设上限，
# 行数变化只记录不判红。
LEGACY_OVER_CEILING = {
    "plugins/org.jiuzhang.editor/dist/ui_ai_copilot.js": 800,
    "plugins/org.jiuzhang.editor/dist/plugin.js": 798,
    "plugins/org.jiuzhang.editor/dist/layout_canvas.css": 791,
    "plugins/org.jiuzhang.editor/dist/ui_batches.js": 776,
    "plugins/org.jiuzhang.editor/dist/ui_columns.js": 786,
    "app/core/pending/dedupe/engine.py": 783,
    # #SPLIT-02 原样迁入录题插件：台账随文件走，行数口径不变（旧 app 路径保留备查）。
    "plugins/org.jiuzhang.editor/backend/pending/dedupe/engine.py": 783,
    "plugins/org.jiuzhang.editor/backend/pending/pool/service.py": 773,
    "plugins/org.jiuzhang.editor/backend/pending/db.py": 676,
    "plugins/org.jiuzhang.editor/backend/pending/service.py": 639,
    "plugins/org.jiuzhang.editor/dist/ui_split_board.js": 779,
    "static/js/stage.js": 775,
    "app/core/pending/pool/service.py": 773,
    "plugins/org.jiuzhang.editor/dist/ui_crop.js": 771,
    "static/css/settings.css": 743,
    "plugins/org.jiuzhang.editor/dist/layout.css": 746,
    "app/core/plugins/lifecycle/update.py": 741,
    "app/core/plugins/registry.py": 729,
    "plugins/org.jiuzhang.paper-gen/dist/core_layout.js": 695,
    "static/js/stage_relay_io.js": 706,
    "app/core/pending/db.py": 676,
    "app/core/pending/service.py": 639,
    "app/core/bank/engine/schema.py": 624,
    "app/core/bank/engine/write.py": 623,
    "plugins/org.jiuzhang.editor/dist/ui_intake.js": 595,
    "app/core/bank/engine/query.py": 593,
    "static/js/st_workspace.js": 564,
    "plugins/org.jiuzhang.paper-gen/dist/plugin.css": 563,
    "app/core/bank/engine/dedupe_signature.py": 540,
    "static/js/stage_command.js": 541,
    "static/js/st_backup.js": 537,
    "app/core/backup/restore.py": 532,
    "plugins/org.jiuzhang.editor/dist/ui_ai.js": 529,
    "plugins/org.jiuzhang.editor/dist/ui_school_dict.js": 520,
    "static/js/stage_frame.js": 521,
    "plugins/org.jiuzhang.paper-gen/dist/plugin.js": 520,
    "app/api/bank.py": 516,
    "plugins/org.jiuzhang.handout/dist/plugin.js": 515,
    "app/core/content/latex_style_dict.py": 506,
    "plugins/org.jiuzhang.bank-engine/backend/bank_engine/dao_console.py": 499,
    "plugins/org.jiuzhang.bank-engine/backend/bank_engine/service.py": 481,
    "plugins/org.jiuzhang.bank-engine/backend/routes.py": 469,
}


def lines_of(path: Path) -> int:
    return len(path.read_text(encoding="utf-8").splitlines())


def rel_of(path: Path) -> str:
    """台账键统一成仓库内相对路径；插件源码在兄弟仓库，键仍以 plugins/ 开头。"""
    try:
        return path.relative_to(ROOT).as_posix()
    except ValueError:
        return "plugins/" + path.relative_to(PLUGIN_SOURCE_DIR).as_posix()


def path_for(rel: str) -> Path:
    if rel.startswith("plugins/"):
        return PLUGIN_SOURCE_DIR / rel[len("plugins/"):]
    return ROOT / rel


def tracked(globs: tuple[str, ...]) -> list[Path]:
    out = []
    for pattern in globs:
        for path in ROOT.glob(pattern):
            if path.is_file():
                out.append(path)
    for pattern in globs:
        if not pattern.startswith("plugins/"):
            continue
        for path in PLUGIN_SOURCE_DIR.glob(pattern[len("plugins/"):]):
            if path.is_file():
                out.append(path)
    return sorted(out)


class Finding(NamedTuple):
    warning: bool
    message: str


def verdict(rel: str, count: int) -> Finding | None:
    """新文件三档：≤450 正常；451–550 只警告；>550 硬拦。台账老文件只记录、不拦也不警告。"""
    if rel in LEGACY_OVER_CEILING:
        return None
    if count > HARD_CEILING:
        return Finding(
            False, f"{rel}（{count} 行；超过硬上限 {HARD_CEILING}）")
    if count > WARN_AT:
        return Finding(
            True,
            f"[WARN] 接近上限：{rel}={count} 行"
            f"（{WARN_AT + 1}–{HARD_CEILING} 区间，须排队拆）")
    return None


def findings(paths) -> tuple[list[str], list[str]]:
    """返回（硬拦列表，警告列表）；警告只提示，不参与失败判定。"""
    failures: list[str] = []
    warnings: list[str] = []
    for path in paths:
        finding = verdict(rel_of(path), lines_of(path))
        if finding is None:
            continue
        (warnings if finding.warning else failures).append(finding.message)
    return failures, warnings


class ScriptSizeCeilingTest(unittest.TestCase):
    """发行资产（插件 dist、底座 static、模板插件）单文件按 ≤450/451–550/>550 三档判。"""

    GLOBS = (
        "plugins/*/dist/**/*.js",
        "plugins/*/dist/**/*.css",
        "plugins/*/backend/**/*.py",
        "static/js/**/*.js",
        "static/css/**/*.css",
        "examples/template-plugin/**/dist/**/*.js",
        "examples/template-plugin/**/dist/**/*.css",
    )

    @staticmethod
    def violations(paths) -> tuple[list[str], list[str]]:
        return findings(paths)

    def test_01_no_oversized_ship_file(self) -> None:
        oversized, warnings = self.violations(tracked(self.GLOBS))
        for message in warnings:
            print(message)
        self.assertEqual(
            oversized, [],
            "以下文件越过 550 行硬上限，按功能拆小再交：%s" % ", ".join(oversized))

    def test_02_no_oversized_host_python(self) -> None:
        oversized, warnings = self.violations(tracked(("app/**/*.py",)))
        for message in warnings:
            print(message)
        self.assertEqual(
            oversized, [],
            "底座 Python 越过 550 行硬上限：[%s]" % ", ".join(oversized))

    def test_03_probe_scripts_are_dev_only(self) -> None:
        """开发期探针不参与门禁，但必须只待在 tools/ 里，不许混进发行目录。"""
        for path in PLUGIN_SOURCE_DIR.glob("**/tools/**/*.py"):
            self.fail(f"探针 {path} 混进了插件发行目录")
        for path in ROOT.glob("app/**/*probe*.py"):
            self.fail(f"探针 {path} 混进了底座")

    def test_04_legacy_files_are_recorded_not_blocked(self) -> None:
        """老文件只打印实测行数供看趋势，行数涨落都不判红；台账保留，用来区分新老文件。"""
        measured = []
        missing = []
        for rel in sorted(LEGACY_OVER_CEILING):
            path = path_for(rel)
            if not path.is_file():
                missing.append(rel)
                continue
            measured.append((rel, lines_of(path)))
        self.assertTrue(measured, "冻结台账里的老文件一个都没解析到，路径映射可能已失效")
        if missing:
            print("老文件缺失：" + ", ".join(missing))
        print("老文件行数：" + " ".join(f"{rel}={count}" for rel, count in measured))


CONTRACT_GLOBS = ScriptSizeCeilingTest.GLOBS + ("app/**/*.py",)


def print_size_warnings() -> int:
    """打印全部 451–550 行新文件的警告，供快门禁透出；只看不拦，不参与判定。"""
    _, warnings = findings(tracked(CONTRACT_GLOBS))
    for message in warnings:
        print(message)
    print(f"体积预警：{len(warnings)} 份文件处于 451–550 行区间，须排队拆")
    return len(warnings)


class CeilingGateProofTest(unittest.TestCase):
    """证明门禁还拦得住：551 行新文件判红，451–550 行只警告，老文件再胖也不拦。"""

    @staticmethod
    def scan(rel: str, count: int) -> tuple[list[str], list[str]]:
        module = sys.modules[__name__]
        with mock.patch.object(module, "rel_of", return_value=rel), \
                mock.patch.object(module, "lines_of", return_value=count):
            return findings([Path(rel)])

    def test_01_new_file_at_551_lines_is_blocked(self) -> None:
        failures, warnings = self.scan("app/core/brand_new_module.py", HARD_CEILING + 1)
        self.assertEqual(
            failures,
            ["app/core/brand_new_module.py（551 行；超过硬上限 550）"])
        self.assertEqual(warnings, [])

    def test_02_new_file_at_550_lines_passes_with_warning(self) -> None:
        failures, warnings = self.scan("app/core/brand_new_module.py", HARD_CEILING)
        self.assertEqual(failures, [])
        self.assertEqual(
            warnings,
            ["[WARN] 接近上限：app/core/brand_new_module.py=550 行"
             "（451–550 区间，须排队拆）"])

    def test_03_new_file_at_451_lines_passes_with_warning(self) -> None:
        failures, warnings = self.scan("app/core/brand_new_module.py", WARN_AT + 1)
        self.assertEqual(failures, [])
        self.assertEqual(
            warnings,
            ["[WARN] 接近上限：app/core/brand_new_module.py=451 行"
             "（451–550 区间，须排队拆）"])

    def test_04_new_file_at_450_lines_passes_without_warning(self) -> None:
        failures, warnings = self.scan("app/core/brand_new_module.py", WARN_AT)
        self.assertEqual(failures, [])
        self.assertEqual(warnings, [])

    def test_05_legacy_file_is_never_blocked_nor_warned(self) -> None:
        rel = "app/core/bank/engine/query.py"
        self.assertIn(rel, LEGACY_OVER_CEILING)
        failures, warnings = self.scan(rel, 1500)
        self.assertEqual(failures, [])
        self.assertEqual(warnings, [])


class PluginAssetWiringTest(unittest.TestCase):
    """拆出去的模块必须真的被 index.html 加载，且加载次序满足依赖方向。"""

    NAMESPACE_RE = re.compile(r"global\.([A-Za-z_$][\w$]*) = \{ create")
    USE_RE = re.compile(r"window\.([A-Za-z_$][\w$]*)\.create")

    @staticmethod
    def local(src: str) -> Path:
        """``./plugin.js`` 与 ``plugin.js`` 是同一个文件；``/static/...`` 归底座。"""
        name = src[2:] if src.startswith("./") else src
        return (ROOT / "static" / name[len("/static/"):]) if name.startswith("/static/") \
            else None

    def plugins(self) -> list[Path]:
        return sorted(p for p in (PLUGIN_SOURCE_DIR).iterdir() if p.is_dir() and manifests.manifest_path(p) is not None)

    @staticmethod
    def _entry(plugin: Path) -> Path:
        manifest = manifests.load_manifest(plugin)
        frontend = (manifest.get("entry") or {}).get("frontend") or "dist/index.html"
        return plugin / frontend

    def test_01_every_local_asset_is_loaded(self) -> None:
        for plugin in self.plugins():
            html = self._entry(plugin)
            if not html.is_file():
                continue
            text = html.read_text(encoding="utf-8")
            raw_listed = re.findall(r'<script src="([^"]+)"', text) +                 re.findall(r'<link rel="stylesheet" href="([^"]+)"', text)
            listed = {
                (v[2:] if v.startswith("./") else v).split("?", 1)[0].split("#", 1)[0]
                for v in raw_listed
            }
            for asset in sorted(html.parent.glob("*.*")):
                if asset.suffix not in (".js", ".css") or asset == html:
                    continue
                self.assertIn(
                    asset.name, listed,
                    f"{asset.name} 在入口目录里却没人加载——要么写进 index.html，要么删掉")

    def test_02_namespace_defined_before_first_use(self) -> None:
        for plugin in self.plugins():
            html = self._entry(plugin)
            if not html.is_file():
                continue
            raw = re.findall(r'<script src="([^"]+)"', html.read_text(encoding="utf-8"))
            order = [
                (s[2:] if s.startswith("./") else s).split("?", 1)[0].split("#", 1)[0]
                for s in raw
            ]
            seq = {}
            for pos, src in enumerate(order):
                path = self.local(src) or html.parent / src
                if not path.is_file():
                    continue
                for name in self.NAMESPACE_RE.findall(path.read_text(encoding="utf-8")):
                    seq.setdefault(name, pos)
            for pos, src in enumerate(order):
                path = self.local(src) or html.parent / src
                if not path.is_file():
                    continue
                for name in self.USE_RE.findall(path.read_text(encoding="utf-8")):
                    if name not in seq:
                        continue  # 别的插件/宿主提供的命名空间不在本包检查范围
                    self.assertLess(
                        seq[name], pos,
                        f"{name} 在 {src} 使用时还没定义：加载次序要调整")


class HostAssetWiringTest(unittest.TestCase):
    """底座拆出去的模块同样要挂在页面上，且命名空间先定义后使用（PLUGIN_SPEC §2.8.3）。

    军令任务四把 stage.js / settings.js / workspace.js 也按功能拆开了，
    光有 800 行门禁守不住「新文件写了没挂」和「挂在用它的脚本之后」这两件事。
    """

    PAGES = ("static/index.html", "static/workspace.html", "static/settings.html",
             "static/plugins.html", "static/dict_console.html")

    def page_assets(self) -> tuple[set, list]:
        listed = set()
        order = []
        for page in self.PAGES:
            text = (ROOT / page).read_text(encoding="utf-8")
            # 引用可能带 ?v= 缓存版本号，落盘比对只认路径部分
            listed |= {self.bare(v) for v in re.findall(r'<script src="/static/js/([^"]+)"', text)}
            listed |= {self.bare(v) for v in re.findall(r'<link rel="stylesheet" href="/static/css/([^"]+)"', text)}
            order.append([self.bare(s) for s in re.findall(r'<script src="/static/js/([^"]+)"', text)])
        return listed, order

    @staticmethod
    def bare(src: str) -> str:
        return src.split("?", 1)[0].split("#", 1)[0]

    def test_01_every_host_asset_is_loaded(self) -> None:
        listed, _ = self.page_assets()
        for folder in ("js", "css"):
            for asset in sorted((ROOT / "static" / folder).glob("*." + folder)):
                self.assertIn(
                    asset.name, listed,
                    f"{asset.name} 躺在 static/{folder} 里却没有页面加载它")

    def test_02_namespace_defined_before_first_use(self) -> None:
        _, orders = self.page_assets()
        for order in orders:
            seq = {}
            for pos, name in enumerate(order):
                path = ROOT / "static" / "js" / name
                if not path.is_file():
                    continue
                for ns in PluginAssetWiringTest.NAMESPACE_RE.findall(path.read_text(encoding="utf-8")):
                    seq.setdefault(ns, pos)
            for pos, name in enumerate(order):
                path = ROOT / "static" / "js" / name
                if not path.is_file():
                    continue
                for ns in PluginAssetWiringTest.USE_RE.findall(path.read_text(encoding="utf-8")):
                    if ns not in seq:
                        continue  # vendor 与页面内联脚本提供的命名空间不在本包检查范围
                    self.assertLess(
                        seq[ns], pos,
                        f"{ns} 在 {name} 使用时还没定义：加载页的脚本次序要调整")


if __name__ == "__main__":
    unittest.main()
