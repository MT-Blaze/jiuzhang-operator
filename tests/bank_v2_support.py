"""把插件仓的 bank-engine 后端装进当前测试进程，供需要真实引擎的用例复用。

只做三件事：按插件源码装载 backend 包、注入临时 ``PluginContext``、把能力登记到
``backend_client``。数据目录、插件目录仍由调用方通过 ``JZO_DATA_DIR`` /
``JZO_PLUGINS_DIR`` 指到临时区，绝不碰本机 ``data/``。
"""

from __future__ import annotations

import importlib.util
import logging
import shutil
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
from app.core.plugins.backend import client as backend_client
from app.core.plugins.backend import services
from jzo_plugin_sdk import PluginContext
from jzo_plugin_sdk.errors import (
    BankConflict,
    BankError,
    BankImportError,
    BankNotFound,
)

PLUGIN_ID = "org.jiuzhang.bank-engine"
PROVIDER_CAPABILITY = "bank.provider"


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


def prepare_plugins_dir(plugins_dir: Path | str, extra: tuple[str, ...] = ()) -> Path:
    """把插件源码整份复制到测试用 ``JZO_PLUGINS_DIR``，供真机子进程装载。

    题库引擎之外，录题工作台后端也已迁入插件仓（POST /api/pending 等路由归它），
    真机用例默认把这两支一起装进临时插件目录。``extra`` 可追加别的插件 id。
    """
    target = Path(plugins_dir) / PLUGIN_ID
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(
        plugin_dir(),
        target,
        ignore=shutil.ignore_patterns("__pycache__", "dev", "models", "*.pyc"),
    )
    for name in ("org.jiuzhang.editor", *extra):
        source = plugin_source_dir() / name
        if not source.is_dir():
            continue
        destination = Path(plugins_dir) / name
        if destination.exists():
            shutil.rmtree(destination)
        shutil.copytree(
            source,
            destination,
            ignore=shutil.ignore_patterns("__pycache__", "dev", "models", "*.pyc"),
        )
    return target


def init_bank(plugin_id: str = PLUGIN_ID, db_path: Path | str | None = None) -> Any:
    """旧仓储测试的入口：装配插件后端并让它自建 v2 库（``db_path`` 仅兼容签名）。"""
    del db_path
    return install(plugin_id)


def _call(plugin_id: str, method: str, *args: Any, **kwargs: Any) -> Any:
    active = services.active(PROVIDER_CAPABILITY)
    if plugin_id and active and str(plugin_id) != active:
        raise BankNotFound(f"题库 {plugin_id} 不是当前活跃题库")
    return backend_client.call(PROVIDER_CAPABILITY, method, *args, **kwargs)


def create_question(plugin_id: str, document: Any, *, sources: Any = None) -> Any:
    return _call(plugin_id, "create_question", document, sources=sources)


def update_question(plugin_id: str, question_id: str, patch: Any, *,
                    sources: Any = None) -> Any:
    return _call(plugin_id, "update_question", question_id, patch, sources=sources)


def delete_question(plugin_id: str, question_id: str) -> Any:
    return _call(plugin_id, "delete_question", question_id)


def get_question(plugin_id: str, question_id: str) -> Any:
    return _call(plugin_id, "get_question", question_id)


def question_sources(plugin_id: str, question_id: str) -> Any:
    return _call(plugin_id, "question_sources", question_id)


def bank_rows_snapshot(plugin_id: str) -> Any:
    return _call(plugin_id, "bank_rows_snapshot")


def bank_rows_for_candidates(plugin_id: str) -> Any:
    return _call(plugin_id, "bank_rows_for_candidates")


def list_questions(plugin_id: str, **filters: Any) -> Any:
    return _call(plugin_id, "list_questions", **filters)


def ensure_bank(plugin_id: str) -> Any:
    return _call(plugin_id, "ensure_bank")


def dashboard_stats(plugin_id: str) -> Any:
    return _call(plugin_id, "dashboard_stats")


def daily_counts(plugin_id: str, days: int = 365) -> Any:
    return _call(plugin_id, "daily_counts", days)


def export_documents(plugin_id: str) -> Any:
    return _call(plugin_id, "export_documents")


def import_questions(plugin_id: str, documents: Any, *, mode: str = "upsert") -> Any:
    return _call(plugin_id, "import_questions", documents, mode=mode)


def textbooks(plugin_id: str) -> Any:
    return _call(plugin_id, "textbooks")


def topics(plugin_id: str, **filters: Any) -> Any:
    return _call(plugin_id, "topics", **filters)


def get_many(plugin_id: str, ids: Any) -> Any:
    return _call(plugin_id, "get_many", ids)


def random_question(plugin_id: str, **filters: Any) -> Any:
    return _call(plugin_id, "random_question", **filters)


def duplicate_groups(plugin_id: str) -> Any:
    return _call(plugin_id, "duplicate_groups")


def merge_questions(plugin_id: str, primary_id: Any, copy_ids: Any) -> Any:
    return _call(plugin_id, "merge_questions", primary_id, copy_ids)


__all__ = [
    "BankConflict",
    "BankError",
    "BankImportError",
    "BankNotFound",
    "PLUGIN_ID",
    "bank_rows_for_candidates",
    "bank_rows_snapshot",
    "create_question",
    "daily_counts",
    "dashboard_stats",
    "delete_question",
    "duplicate_groups",
    "engine_db_path",
    "ensure_bank",
    "export_documents",
    "get_many",
    "get_question",
    "import_questions",
    "init_bank",
    "install",
    "list_questions",
    "merge_questions",
    "plugin_dir",
    "plugin_source_dir",
    "prepare_plugins_dir",
    "question_sources",
    "random_question",
    "textbooks",
    "topics",
    "uninstall",
    "update_question",
]
