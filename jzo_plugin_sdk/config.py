"""宿主路径与配置门面：插件按 ``PluginContext`` 绑定工作区后读到与底座同一批路径。

未绑定时退回底座当前工作区配置，供只做单元导入的测试使用。插件不得直接
``import app``；需要路径、插件目录或引擎根时只经本门面取。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from app.core import config as _impl
from app.core.config import settings as _base_settings

PROJECT_ROOT = _impl.PROJECT_ROOT


class _BoundSettings:
    """包一层底座 Settings：路径类属性优先用插件 context 注入的目录。"""

    def __init__(self) -> None:
        self._workspace: Path | None = None
        self._root: Path | None = None

    def bind(self, workspace_data_dir: Path, root_data_dir: Path | None) -> None:
        self._workspace = Path(workspace_data_dir)
        self._root = Path(root_data_dir) if root_data_dir is not None else None

    @property
    def data_dir(self) -> Path:
        return self._workspace or Path(_base_settings.data_dir)

    @property
    def database_path(self) -> Path:
        return self.data_dir / self._base_attr("database_path").name

    @property
    def uploads_dir(self) -> Path:
        return self.data_dir / self._base_attr("uploads_dir").name

    @property
    def pending_db_path(self) -> Path:
        return self.data_dir / self._base_attr("pending_db_path").name

    @property
    def pending_assets_dir(self) -> Path:
        return self.data_dir / self._base_attr("pending_assets_dir").name

    @property
    def pool_assets_dir(self) -> Path:
        return self.data_dir / self._base_attr("pool_assets_dir").name

    @property
    def config_path(self) -> Path:
        return self.data_dir / self._base_attr("config_path").name

    @property
    def latex_norm_db_path(self) -> Path:
        if self._root is not None:
            return self._root / self._base_attr("latex_norm_db_path").name
        return Path(_base_settings.latex_norm_db_path)

    @staticmethod
    def _base_attr(name: str) -> Path:
        return Path(getattr(_base_settings, name))

    def __getattr__(self, name: str) -> Any:
        return getattr(_base_settings, name)


settings = _BoundSettings()


def bind_context(context: Any) -> None:
    settings.bind(context.workspace_data_dir, getattr(context, "root_data_dir", None))


def current_workspace_id() -> str:
    return _impl.current_workspace_id()


def workspace_data_dir(workspace_id: Any = None) -> Path:
    return _impl.workspace_data_dir(workspace_id)


def workspace_storage_dir(workspace_id: Any = None) -> Path:
    return _impl.workspace_storage_dir(workspace_id)


def root_data_dir() -> Path:
    return _impl.root_data_dir()


def plugins_dir() -> Path:
    return _impl.plugins_dir()


def env_file_path() -> Path:
    return _impl.env_file_path()


def plugin_source_root() -> Path | None:
    return _impl.plugin_source_root()


def load_current_workspace() -> str:
    return _impl.load_current_workspace()


__all__ = [
    "PROJECT_ROOT",
    "bind_context",
    "current_workspace_id",
    "env_file_path",
    "load_current_workspace",
    "plugin_source_root",
    "plugins_dir",
    "root_data_dir",
    "settings",
    "workspace_data_dir",
    "workspace_storage_dir",
]
