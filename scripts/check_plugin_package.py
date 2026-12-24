# -*- coding: utf-8 -*-
"""插件包结构只读校验（L0 门禁）。

逐个检查插件源码根下所有含 plugin.toml 的目录：目录名 == 清单 id、字段齐全、
``[backend]`` 声明与目录结构对得上且不 import app、LICENSE 为 AGPL-3.0 全文。
底座不内置官方插件清单，检查范围来自磁盘。

用法：.venv/Scripts/python.exe scripts/check_plugin_package.py
只读，不写任何文件；违反 L0 即 rc=1。
"""
from __future__ import annotations

import ast
import re
import sys
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.config import plugin_source_root  # noqa: E402

PLUGIN_SOURCE_DIR = plugin_source_root() or (ROOT / "plugins")
from app.core.plugins.contract import manifests  # noqa: E402

ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]*(?:\.[a-z0-9][a-z0-9-]*){2,}$")
SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+$")
FACTORY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
BACKEND_API_VERSIONS = {"1.0"}
REQUIRED_FIELDS = (
    "id", "name", "version", "api_version", "schema_version", "kind",
    "min_host_version", "license", "author", "description",
    "capabilities", "permissions", "bus", "slots",
)

failures: list[str] = []
notes: list[str] = []


def fail(msg: str) -> None:
    failures.append(msg)


def _backend_app_imports(base: Path) -> list[str]:
    hits: list[str] = []
    files = [base] if base.is_file() else sorted(base.rglob("*.py"))
    for path in files:
        if "__pycache__" in path.parts:
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        except (OSError, SyntaxError) as exc:
            fail(f"{path}: 无法解析（{exc}）")
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name == "app" or alias.name.startswith("app."):
                        hits.append(f"{path}:{node.lineno}: import {alias.name}")
            elif isinstance(node, ast.ImportFrom) and not node.level:
                module = node.module or ""
                if module == "app" or module.startswith("app."):
                    hits.append(f"{path}:{node.lineno}: from {module} import ...")
    return hits


def check_backend(plugin_dir: Path, manifest: dict) -> None:
    """``[backend]`` 可选的通用后端声明；有 backend/ 却没声明同样判红。"""
    backend = manifest.get("backend")
    backend_dir = plugin_dir / "backend"
    if backend is None:
        if backend_dir.exists():
            fail(f"{plugin_dir.name}: 存在 backend/ 但清单没有声明 [backend]")
        return
    if not isinstance(backend, dict):
        fail(f"{plugin_dir.name}: [backend] 必须是表")
        return
    module = backend.get("module", "backend")
    if not isinstance(module, str) or not module.strip():
        fail(f"{plugin_dir.name}: backend.module 必须是非空字符串")
        return
    relative = PurePosixPath(module)
    if relative.is_absolute() or ".." in relative.parts:
        fail(f"{plugin_dir.name}: backend.module 必须是包内相对路径")
        return
    target = plugin_dir.joinpath(*relative.parts)
    if not target.exists():
        fail(f"{plugin_dir.name}: backend.module 指向的目录或文件不存在（{module}）")
        return
    if target.is_dir() and not (target / "__init__.py").is_file():
        fail(f"{plugin_dir.name}: backend 目录缺少 __init__.py")
    if target.is_file() and target.suffix != ".py":
        fail(f"{plugin_dir.name}: backend.module 只接受目录或 .py 文件")
    factory = backend.get("factory", "create")
    if not isinstance(factory, str) or not FACTORY_RE.match(factory):
        fail(f"{plugin_dir.name}: backend.factory 必须是合法函数名")
    api_version = backend.get("api_version", "1.0")
    if api_version not in BACKEND_API_VERSIONS:
        fail(f"{plugin_dir.name}: backend.api_version 只支持 "
             + "、".join(sorted(BACKEND_API_VERSIONS)))
    for hit in _backend_app_imports(target):
        fail(f"{plugin_dir.name}: backend 禁止 import app（{hit}）")


def check_manifest(plugin_dir: Path) -> None:
    if (plugin_dir / manifests.LEGACY_PLUGIN_MANIFEST).exists():
        fail(f"{plugin_dir.name}: 官方插件目录不许留 {manifests.LEGACY_PLUGIN_MANIFEST}")
    manifest_path = manifests.manifest_path(plugin_dir)
    if manifest_path is None:
        fail(f"{plugin_dir.name}: 缺 {manifests.PLUGIN_MANIFEST}")
        return
    try:
        manifest = manifests.load_manifest(plugin_dir)
    except Exception as exc:  # noqa: BLE001 - 门禁要把解析失败如实报出来
        fail(f"{plugin_dir.name}: {manifests.PLUGIN_MANIFEST} 解析失败（{exc}）")
        return

    if manifest.get("id") != plugin_dir.name:
        fail(f"{plugin_dir.name}: 顶层目录名 != 清单的 id（{manifest.get('id')!r}）")
    if not ID_RE.match(str(manifest.get("id", ""))):
        fail(f"{plugin_dir.name}: id 不符合反向域名格式")
    for field in REQUIRED_FIELDS:
        if field not in manifest:
            fail(f"{plugin_dir.name}: 清单缺字段 {field}")
    for field in ("version", "min_host_version"):
        value = manifest.get(field)
        if value is not None and not SEMVER_RE.match(str(value)):
            fail(f"{plugin_dir.name}: {field}={value!r} 不是语义化版本 x.y.z")
    engine = manifest.get("engine")
    if isinstance(engine, dict):
        host = engine.get("host_version")
        if host is not None and not SEMVER_RE.match(str(host)):
            fail(f"{plugin_dir.name}: engine.host_version={host!r} 不是语义化版本")

    check_backend(plugin_dir, manifest)
    if manifest.get("license") != "AGPL-3.0-only":
        fail(f"{plugin_dir.name}: license 必须是 AGPL-3.0-only，当前 {manifest.get('license')!r}")

    license_path = plugin_dir / "LICENSE"
    if not license_path.is_file():
        fail(f"{plugin_dir.name}: 缺 LICENSE 文件")
    else:
        head = license_path.read_text(encoding="utf-8", errors="replace")[:400]
        if "GNU AFFERO GENERAL PUBLIC LICENSE" not in head or "Version 3" not in head:
            fail(f"{plugin_dir.name}: LICENSE 不是 GNU AGPL v3 全文")

    if manifest.get("kind") == "ui":
        notes.append(f"{plugin_dir.name}: kind=ui 需在装载时确认沙箱 iframe 与净化链路")


def main() -> int:
    if not PLUGIN_SOURCE_DIR.is_dir():
        fail(f"找不到插件源码根 {PLUGIN_SOURCE_DIR}：设置 JZO_PLUGIN_SOURCE_DIR 或检出同级 jiuzhang-plugins")
        return 1
    plugin_dirs = sorted(
        path for path in PLUGIN_SOURCE_DIR.iterdir()
        if path.is_dir() and manifests.manifest_path(path) is not None
    )
    for path in plugin_dirs:
        check_manifest(path)

    seed = PLUGIN_SOURCE_DIR / "org.jiuzhang.core-bank"
    if seed.is_dir() and manifests.manifest_path(seed) is not None:
        fail("种子库 org.jiuzhang.core-bank 出现了插件清单，它不应该是插件")

    for note in notes:
        print(f"[NOTE] {note}")
    if failures:
        for item in failures:
            print(f"[FAIL] {item}")
        print(f"check-plugin-package: {len(failures)} 项违反 L0")
        return 1
    print(f"check-plugin-package: PASS（插件 {len(plugin_dirs)} 支，结构红线全部通过）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
