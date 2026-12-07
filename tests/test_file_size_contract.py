# -*- coding: utf-8 -*-
"""单文件体积门禁（最高铁律【500行红线】/ 军令任务四、五）：巨无霸文件一律不许存在。

根 ``AGENTS.md`` 铁律四（2026-12-06 主公裁决现行口径）：单文件以 500 行左右为宜，
**≤550 行正常（451–550 行只记录、不强制拆）；551–1000 行「注意」——记一笔并输出，不强制拆；
>1000 行必须拆**。550 已从硬拦降为预警，1000 是唯一的强制拆分线。光写在文档里守不住：
录题插件曾经一份 plugin.js 冲到 5876 行。这个测试把红线变成机械判据，覆盖四处：

1. 发行包内的 JS 与 CSS（``plugins/*/dist``）、底座静态资源（``static/js``、``static/css``）、
   模板插件（``examples/template-plugin``）——**每份都按四档判**；
2. 插件 ``dist`` 里的每个本地 JS/CSS 都必须被 ``index.html`` 引到，写了不引等于没发货；
   底座同样：``static/js``、``static/css`` 里的每一份都得有加载页引它（HostAssetWiringTest）；
3. 按 ``create(deps)`` 拆模块后，被依赖的命名空间必须**在加载次序里排在前面**，
   否则组合根执行时 ``window.Jzo*`` 还不存在，白屏都算轻的——插件与底座两条链都钉这条；
4. 底座 Python（``app/**``）同样按四档判——拆库时留下的教训：2226 行的
   ``app/core/bank/service.py`` 让契约测试无处下手。

``LEGACY_OVER_CEILING`` 是迁移冻结台账：它只回答「哪些文件算老文件」。老文件不再拦——
行数随功能调整可涨可落，测试只打印实测行数供看趋势，越过 550 时另记一笔 ``[NOTE]``、
越过 1000 时打一行 ``[待拆]``（台账存量，不判红）；已有用户「保留不拆」裁决的条目
（``KEEP_OVER_1000``）改打 ``[保留]``。台账本身必须保留，删了下次就分不清谁新谁老。不在台账里的文件一律按新文件对待：
451–550 行只记录（允许存在，不强制拆），551–1000 行记一笔并输出（``[WARN]``，不判红），
越过 1000 行直接判红，新拆出来的模块也一样。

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
# 2026-12-06 主公裁决：500 行左右为宜；550 由硬拦降为预警，1000 成为强制拆分线。
WARN_AT = 450        # 451 起只记录行数；500 左右才是"宜"的目标，不做判据
SOFT_CEILING = 550   # ≤550 正常；551–1000 记一笔（注意），不强制拆
SPLIT_CEILING = 1000  # >1000 必须拆，唯一判红线
# 开发期脚本不在发行范围里，探针本身就是要一口气跑完一条链，不套体积分档。
DEV_ONLY = ("tools",)
# 老文件名单（路径 → 冻结时实测行数，仅历史参考）。仍在的老文件只加不减；搬走/退役的路径划掉——
# 台账不登记不存在的路径，否则每次门禁都会误报「老文件缺失」。老文件不判红（存量待拆），
# 行数变化只记录；越过 550 的另打一行 [NOTE] 便于看趋势。
# 2026-12-06 清理：#SPLIT-01B 旧 core-bank 退役、#SPLIT-02 录题后端整体迁入插件后，以下旧 app 路径
# 已随搬迁删除，实现改在 plugins/ 下另行登记（题库见 org.jiuzhang.bank-engine，录题见
# org.jiuzhang.editor），因此不再作为台账键保留：
#   app/api/bank.py；app/core/bank/engine/{dedupe_signature,query,schema,write}.py；
#   app/core/pending/{db,dedupe/engine,pool/service,service}.py
LEGACY_OVER_CEILING = {
    "plugins/org.jiuzhang.editor/dist/ui_ai_copilot.js": 808,
    "plugins/org.jiuzhang.editor/dist/plugin.js": 844,
    "plugins/org.jiuzhang.editor/dist/layout_canvas.css": 836,
    # 2026-12-07：列表渲染 / 排序筛选 / 日期 / 徽标整块拆去同目录 ui_batch_view.js，
    # 本文件 1109 → 715 行；台账条目留着（只减不增），行数按拆分后实测更新。
    "plugins/org.jiuzhang.editor/dist/ui_batches.js": 715,
    "plugins/org.jiuzhang.editor/dist/ui_columns.js": 800,
    # #SPLIT-02 原样迁入录题插件：台账随文件走，行数口径不变（旧 app 路径已随搬迁划掉）。
    "plugins/org.jiuzhang.editor/backend/pending/dedupe/engine.py": 776,
    "plugins/org.jiuzhang.editor/backend/pending/pool/service.py": 782,
    "plugins/org.jiuzhang.editor/backend/pending/db.py": 679,
    "plugins/org.jiuzhang.editor/backend/pending/service.py": 661,
    "plugins/org.jiuzhang.editor/dist/ui_split_board.js": 779,
    "static/js/stage.js": 781,
    "plugins/org.jiuzhang.editor/dist/ui_crop.js": 771,
    "static/css/settings.css": 743,
    "plugins/org.jiuzhang.editor/dist/layout.css": 748,
    "app/core/plugins/lifecycle/update.py": 742,
    "app/core/plugins/registry.py": 829,
    "plugins/org.jiuzhang.paper-gen/dist/core_layout.js": 695,
    "static/js/stage_relay_io.js": 770,
    "plugins/org.jiuzhang.editor/dist/ui_intake.js": 725,
    "static/js/st_workspace.js": 564,
    "plugins/org.jiuzhang.paper-gen/dist/plugin.css": 563,
    "static/js/stage_command.js": 521,
    "static/js/st_backup.js": 537,
    "app/core/backup/restore.py": 532,
    "plugins/org.jiuzhang.editor/dist/ui_school_dict.js": 520,
    "static/js/stage_frame.js": 519,
    "plugins/org.jiuzhang.paper-gen/dist/plugin.js": 520,
    "app/core/content/latex_style_dict.py": 506,
    "plugins/org.jiuzhang.bank-engine/backend/bank_engine/dao_console.py": 510,
    "plugins/org.jiuzhang.bank-engine/backend/bank_engine/service.py": 494,
    "plugins/org.jiuzhang.bank-engine/backend/routes.py": 485,
}
# 用户裁决「保留不拆」的台账条目（rel → 裁决记录）：越过 1000 行也只打一行 [保留]，不进 [待拆]。
# 只收台账里已有的键，且必须有裁决记录（.qoder/records/sys/）可查；新增条目要用户明说，不许自己塞。
KEEP_OVER_1000 = {
    "plugins/org.jiuzhang.editor/dist/ui_columns.js": "2026-12-06 用户裁决暂不拆",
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
    """新文件四档：≤450 正常；451–550 只记录；551–1000 记一笔（注意，不判红）；>1000 判红。

    台账老文件不判红（存量待拆）：越过 550 打一行 [NOTE] 记趋势，越过 1000 打一行 [待拆]；
    其中已有用户「保留不拆」裁决（``KEEP_OVER_1000``）的改打 [保留]，不再催拆。其余只由
    test_04 全量打印。
    """
    if rel in LEGACY_OVER_CEILING:
        if count > SPLIT_CEILING:
            # 台账存量超 1000：不立即判红（否则逼人往台账里塞豁免），但每次门禁必须亮出来。
            # 已有用户「保留不拆」裁决的条目改打 [保留]，不再催拆。
            reason = KEEP_OVER_1000.get(rel)
            if reason:
                return Finding(True, f"[保留] {rel}={count} 行（{reason}）")
            return Finding(True, f"[待拆] {rel}={count} 行（存量超 1000，需拆）")
        if count > SOFT_CEILING:
            return Finding(
                True,
                f"[NOTE] 台账老文件 {rel}={count} 行"
                f"（{SOFT_CEILING + 1}–{SPLIT_CEILING} 区间，记一笔，不强制拆）")
        return None  # ≤550 的老文件连记录都不必，test_04 会打印全量行数
    if count > SPLIT_CEILING:
        return Finding(
            False, f"{rel}（{count} 行；超过 {SPLIT_CEILING} 行强制拆分线）")
    if count > SOFT_CEILING:
        return Finding(
            True,
            f"[WARN] 越过 550 参考线：{rel}={count} 行"
            f"（{SOFT_CEILING + 1}–{SPLIT_CEILING} 区间，记一笔，不强制拆）")
    if count > WARN_AT:
        return Finding(
            True,
            f"[WARN] 接近上限：{rel}={count} 行"
            f"（{WARN_AT + 1}–{SOFT_CEILING} 区间，仅记录，不强制拆）")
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
    """发行资产（插件 dist、底座 static、模板插件）单文件按 ≤450／451–550／551–1000／>1000 四档判。"""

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
            "以下文件越过 1000 行强制拆分线，按功能拆小再交：%s" % ", ".join(oversized))

    def test_02_no_oversized_host_python(self) -> None:
        oversized, warnings = self.violations(tracked(("app/**/*.py",)))
        for message in warnings:
            print(message)
        self.assertEqual(
            oversized, [],
            "底座 Python 越过 1000 行强制拆分线：[%s]" % ", ".join(oversized))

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
    """打印 551–1000 行（记一笔）与 451–550 行（仅记录）的清单，供快门禁透出；只看不拦。"""
    _, warnings = findings(tracked(CONTRACT_GLOBS))
    for message in warnings:
        print(message)
    record = [w for w in warnings if "451–550" in w]
    over = [w for w in warnings if "451–550" not in w]
    pending = [w for w in warnings if w.startswith("[待拆]")]
    kept = [w for w in warnings if w.startswith("[保留]")]
    print(f"体积预警：{len(over)} 份文件超过 550 行"
          f"（551–1000 行区间＝注意，记一笔不强制拆；台账老文件只记录）；"
          f"{len(record)} 份处于 451–550 行区间（仅记录）；"
          f"台账存量超 1000 行待拆 {len(pending)} 份、经用户裁决保留 {len(kept)} 份")
    return len(warnings)


class CeilingGateProofTest(unittest.TestCase):
    """证明门禁还拦得住：1001 行新文件判红；551–1000 行只记一笔；台账老文件不判红，
    其中用户裁决保留的只打 [保留]。"""

    @staticmethod
    def scan(rel: str, count: int) -> tuple[list[str], list[str]]:
        module = sys.modules[__name__]
        with mock.patch.object(module, "rel_of", return_value=rel), \
                mock.patch.object(module, "lines_of", return_value=count):
            return findings([Path(rel)])

    def test_01_new_file_at_1001_lines_is_blocked(self) -> None:
        failures, warnings = self.scan("app/core/brand_new_module.py", SPLIT_CEILING + 1)
        self.assertEqual(
            failures,
            ["app/core/brand_new_module.py（1001 行；超过 1000 行强制拆分线）"])
        self.assertEqual(warnings, [])

    def test_02_new_file_at_1000_lines_passes_with_note(self) -> None:
        failures, warnings = self.scan("app/core/brand_new_module.py", SPLIT_CEILING)
        self.assertEqual(failures, [])
        self.assertEqual(
            warnings,
            ["[WARN] 越过 550 参考线：app/core/brand_new_module.py=1000 行"
             "（551–1000 区间，记一笔，不强制拆）"])

    def test_03_new_file_at_551_lines_passes_with_note(self) -> None:
        failures, warnings = self.scan("app/core/brand_new_module.py", SOFT_CEILING + 1)
        self.assertEqual(failures, [])
        self.assertEqual(
            warnings,
            ["[WARN] 越过 550 参考线：app/core/brand_new_module.py=551 行"
             "（551–1000 区间，记一笔，不强制拆）"])

    def test_04_new_file_at_550_lines_is_record_only(self) -> None:
        failures, warnings = self.scan("app/core/brand_new_module.py", SOFT_CEILING)
        self.assertEqual(failures, [])
        self.assertEqual(
            warnings,
            ["[WARN] 接近上限：app/core/brand_new_module.py=550 行"
             "（451–550 区间，仅记录，不强制拆）"])

    def test_05_new_file_at_451_lines_is_record_only(self) -> None:
        failures, warnings = self.scan("app/core/brand_new_module.py", WARN_AT + 1)
        self.assertEqual(failures, [])
        self.assertEqual(
            warnings,
            ["[WARN] 接近上限：app/core/brand_new_module.py=451 行"
             "（451–550 区间，仅记录，不强制拆）"])

    def test_06_new_file_at_450_lines_passes_without_warning(self) -> None:
        failures, warnings = self.scan("app/core/brand_new_module.py", WARN_AT)
        self.assertEqual(failures, [])
        self.assertEqual(warnings, [])

    def test_07_legacy_file_at_826_gets_note_not_red(self) -> None:
        """老文件只记一笔：826 行的 stage_relay_io.js 在新口径下必须转绿。"""
        rel = "static/js/stage_relay_io.js"
        self.assertIn(rel, LEGACY_OVER_CEILING)
        failures, warnings = self.scan(rel, 826)
        self.assertEqual(failures, [])
        self.assertEqual(
            warnings,
            ["[NOTE] 台账老文件 static/js/stage_relay_io.js=826 行"
             "（551–1000 区间，记一笔，不强制拆）"])

    def test_08_legacy_file_over_1000_prints_pending_line(self) -> None:
        """台账老文件已破 1000：不判红，但每次门禁必须打一行 [待拆]；台账只减不增。"""
        rel = "app/core/plugins/registry.py"
        self.assertIn(rel, LEGACY_OVER_CEILING)
        failures, warnings = self.scan(rel, 1034)
        self.assertEqual(failures, [])
        self.assertEqual(
            warnings,
            ["[待拆] app/core/plugins/registry.py=1034 行（存量超 1000，需拆）"])

    def test_09_user_kept_legacy_file_prints_keep_line(self) -> None:
        """用户裁决保留的台账条目：只打一行 [保留] 说明不拆，不判红、也不催拆。"""
        rel = "plugins/org.jiuzhang.editor/dist/ui_columns.js"
        self.assertIn(rel, LEGACY_OVER_CEILING)
        self.assertIn(rel, KEEP_OVER_1000)
        failures, warnings = self.scan(rel, 1034)
        self.assertEqual(failures, [])
        self.assertEqual(
            warnings,
            ["[保留] plugins/org.jiuzhang.editor/dist/ui_columns.js=1034 行"
             "（2026-12-06 用户裁决暂不拆）"])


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
             "static/plugins.html")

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
