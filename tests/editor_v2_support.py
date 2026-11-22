"""把 editor 插件后端的模块挂到旧 ``app.core.*`` / ``app.api.*`` 名下，供单元测试复用。

录题后端已整体迁入插件仓；底座不再保留这些模块。测试仍按历史路径断言，
本模块只做**别名**：真实模块仍是插件包里那一份，避免复制两套实现。
不调用 ``create()``，因此不会绑定数据目录，也不会写真实 ``data/``。
"""

from __future__ import annotations

import importlib
import importlib.util
import logging
import pkgutil
import sys
from pathlib import Path
from types import ModuleType

from app.core.config import plugin_source_root

PLUGIN_ID = "org.jiuzhang.editor"
_MODULE_NAME = "jzo_plugin_backend_test_editor_v2"

# 插件子包 → 旧底座模块前缀
_ALIASES = {
    "ingest": "app.core.ingest",
    "pending": "app.core.pending",
    "ai": "app.core.ai",
    "questions.store": "app.core.question_store",
    "questions.models": "app.core.question_models",
}

_installed: ModuleType | None = None


def plugin_dir() -> Path:
    root = plugin_source_root()
    if root is None:
        root = Path(__file__).resolve().parents[1] / "plugins"
    return Path(root) / PLUGIN_ID


def _load_backend() -> ModuleType:
    base = plugin_dir() / "backend"
    for key in [key for key in sys.modules if key == _MODULE_NAME or key.startswith(_MODULE_NAME + ".")]:
        del sys.modules[key]
    spec = importlib.util.spec_from_file_location(
        _MODULE_NAME, base / "__init__.py", submodule_search_locations=[str(base)]
    )
    if spec is None or spec.loader is None:
        raise RuntimeError(f"无法装载 editor 插件后端：{base}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[_MODULE_NAME] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        sys.modules.pop(_MODULE_NAME, None)
        raise
    return module


def _import_all(backend: Path) -> None:
    for info in pkgutil.walk_packages([str(backend)], prefix=_MODULE_NAME + "."):
        importlib.import_module(info.name)


def _suffix_of(key: str, root: str) -> str | None:
    if key == root:
        return ""
    prefix = root + "."
    if key.startswith(prefix):
        return key[len(prefix):]
    return None


def _rebind_logger(module: ModuleType, plugin_name: str, alias_name: str) -> None:
    """插件模块 ``logger = getLogger(__name__)`` 用的是插件包名；挂别名后改回历史名，
    测试里的 ``assertLogs("app.core.…")`` 才还能盯住同一条日志。"""
    current = getattr(module, "logger", None)
    if isinstance(current, logging.Logger) and current.name == plugin_name:
        module.logger = logging.getLogger(alias_name)


def _register() -> None:
    backend = plugin_dir() / "backend"
    _load_backend()
    _import_all(backend)

    for key, module in list(sys.modules.items()):
        if not isinstance(module, ModuleType):
            continue
        for sub, old_root in _ALIASES.items():
            plugin_root = f"{_MODULE_NAME}.{sub}"
            suffix = _suffix_of(key, plugin_root)
            if suffix is not None:
                old_name = old_root + (("." + suffix) if suffix else "")
                if sys.modules.setdefault(old_name, module) is module:
                    _rebind_logger(module, key, old_name)
        suffix = _suffix_of(key, _MODULE_NAME + ".api")
        if suffix and suffix != "__init__":
            alias_name = "app.api." + suffix
            if sys.modules.setdefault(alias_name, module) is module:
                _rebind_logger(module, key, alias_name)

    # 让 ``from app.core import question_store`` 与 ``from app.api import questions`` 也能命中。
    core_pkg = importlib.import_module("app.core")
    api_pkg = importlib.import_module("app.api")
    for old, module in list(sys.modules.items()):
        if old == "app.core.question_store":
            setattr(core_pkg, "question_store", module)
        elif old == "app.core.question_models":
            setattr(core_pkg, "question_models", module)
        elif old.startswith("app.api.") and old.count(".") == 2:
            setattr(api_pkg, old.rsplit(".", 1)[1], module)


def install() -> ModuleType:
    global _installed
    if _installed is None:
        _register()
        _installed = sys.modules[_MODULE_NAME]
    return _installed


def aggregate_router():
    """插件后端的整包路由（原底座编辑态路由的并集），供挂载断言复用。"""
    install()
    api_pkg = importlib.import_module(_MODULE_NAME + ".api")
    return api_pkg.build_router()


install()


__all__ = ["PLUGIN_ID", "aggregate_router", "install", "plugin_dir"]
