"""把插件仓的 bank-engine 后端装进当前测试进程，供需要真实引擎的用例复用。

只做三件事：按插件源码装载 backend 包、注入临时 ``PluginContext``、把能力登记到
``backend_client``。数据目录、插件目录仍由调用方通过 ``JZO_DATA_DIR`` /
``JZO_PLUGINS_DIR`` 指到临时区，绝不碰本机 ``data/``。
"""

from __future__ import annotations

import importlib.util
import logging
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

from app.core.config import (
    current_workspace_id,
    plugin_source_root,
    root_data_dir,
    settings,
)
from app.core.plugins.backend import services
from jzo_plugin_sdk import PluginContext

PLUGIN_ID = "org.jiuzhang.bank-engine"


def plugin_source_dir() -> Path:
    root = plugin_source_root()
    if root is None:
        return Path(__file__).resolve().parents[1] / "plugins"
    return Path(root)


def plugin_dir(plugin_id: str = PLUGIN_ID) -> Path:
    return plugin_source_dir() / plugin_id


def engine_db_path(data_dir: Path | str | None = None,
                   plugin_id: str = PLUGIN_ID) -> Path:
    base = Path(data_dir) if data_dir is not None else Path(settings.data_dir)
    return base / "banks" / f"{plugin_id}.v2.db"


def _load_backend(plugin_id: str) -> ModuleType:
    base = plugin_dir(plugin_id) / "backend"
    name = "jzo_plugin_backend_test_" + plugin_id.replace(".", "_").replace("-", "_")
    for key in [key for key in sys.modules if key == name or key.startswith(name + ".")]:
        del sys.modules[key]
    spec = importlib.util.spec_from_file_location(
        name, base / "__init__.py", submodule_search_locations=[str(base)]
    )
    if spec is None or spec.loader is None:
        raise RuntimeError(f"无法装载插件后端：{base}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        sys.modules.pop(name, None)
        raise
    return module


def install(plugin_id: str = PLUGIN_ID) -> Any:
    """装载并登记 ``bank.provider``，返回插件后端对象（已 ``start`` 建库）。"""
    module = _load_backend(plugin_id)
    factory = getattr(module, "create", None)
    if not callable(factory):
        raise RuntimeError(f"{plugin_id} 的 backend 缺 create()")
    context = PluginContext(
        plugin_id=plugin_id,
        plugin_dir=plugin_dir(plugin_id),
        workspace_data_dir=Path(settings.data_dir),
        workspace_id=current_workspace_id(),
        host_version="test",
        logger=logging.getLogger(f"test.bank.{plugin_id}"),
        root_data_dir=Path(root_data_dir()),
    )
    service = factory(context)
    starter = getattr(service, "start", None)
    if callable(starter):
        starter()
    services.register(plugin_id, "bank.provider", service)
    return service


def uninstall(plugin_id: str = PLUGIN_ID) -> None:
    services.unregister(plugin_id)


__all__ = [
    "PLUGIN_ID",
    "engine_db_path",
    "install",
    "plugin_dir",
    "plugin_source_dir",
    "uninstall",
]
