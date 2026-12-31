from __future__ import annotations
import os
from pathlib import Path
from app.core.workspace_paths import (
    CURRENT_WORKSPACE_FILENAME,
    DATABASE_FILENAME,
    DEFAULT_WORKSPACE_ID,
    PROJECT_ROOT,
    WORKSPACE_ID_RE,
    current_workspace_pointer_path,
    env_file_path_for,
    read_current_workspace_pointer,
    root_data_dir,
    valid_workspace_id,
    workspace_data_dir,
    workspace_storage_dir,
    write_current_workspace_pointer, )
__all__ = [
    "CURRENT_WORKSPACE_FILENAME",
    "DATABASE_FILENAME",
    "DEFAULT_WORKSPACE_ID",
    "PROJECT_ROOT",
    "WORKSPACE_ID_RE",
    "Settings",
    "current_workspace_id",
    "current_workspace_pointer_path",
    "default_database_path",
    "env_file_path",
    "load_current_workspace",
    "plugin_source_root",
    "plugins_dir",
    "root_data_dir",
    "settings",
    "switch_workspace",
    "workspace_data_dir",
    "workspace_storage_dir", ]
def default_database_path() -> Path:
    return root_data_dir() / DATABASE_FILENAME
class Settings:
    project_root: Path = PROJECT_ROOT
    static_dir: Path = PROJECT_ROOT / "static"
    docs_dir: Path = PROJECT_ROOT / "docs"
    workspace_id: str | None = None
    @property
    def data_dir(self) -> Path:
        return workspace_data_dir(self.workspace_id or DEFAULT_WORKSPACE_ID)
    @property
    def database_path(self) -> Path:
        return self.data_dir / DATABASE_FILENAME
    @property
    def uploads_dir(self) -> Path:
        return self.data_dir / "uploads"
    @property
    def pending_db_path(self) -> Path:
        return self.data_dir / "pending.db"
    @property
    def latex_norm_db_path(self) -> Path:
        return root_data_dir() / "latex_norm.db"
    @property
    def pending_assets_dir(self) -> Path:
        return self.data_dir / "pending_assets"
    @property
    def pool_assets_dir(self) -> Path:
        return self.data_dir / "pool_assets"
    @property
    def config_path(self) -> Path:
        return self.data_dir / "config.toml"
    host: str = os.environ.get("JZO_HOST", "127.0.0.1")
    port: int = int(os.environ.get("JZO_PORT", "65496"))
settings = Settings()
def current_workspace_id() -> str:
    return settings.workspace_id or DEFAULT_WORKSPACE_ID
def plugins_dir() -> Path:
    override = os.environ.get("JZO_PLUGINS_DIR", "").strip()
    if override:
        return Path(override)
    bundled = PROJECT_ROOT / "plugins"
    if bundled.is_dir():
        return bundled
    source = plugin_source_root()
    return source if source is not None else bundled
def plugin_source_root() -> Path | None:
    override = os.environ.get("JZO_PLUGIN_SOURCE_DIR", "").strip()
    if override:
        return Path(override)
    bundled = PROJECT_ROOT / "plugins"
    if bundled.is_dir():
        return bundled
    sibling = PROJECT_ROOT.parent / "jiuzhang-plugins" / "src"
    if sibling.is_dir():
        return sibling
    return None
def env_file_path() -> Path:
    override = os.environ.get("JZO_ENV_FILE", "").strip()
    if override:
        return Path(override)
    return env_file_path_for(current_workspace_id())
def load_current_workspace() -> str:
    workspace_id = read_current_workspace_pointer() or DEFAULT_WORKSPACE_ID
    settings.workspace_id = None if workspace_id == DEFAULT_WORKSPACE_ID else workspace_id
    return workspace_id
def switch_workspace(workspace_id: str | None) -> None:
    resolved = workspace_id or DEFAULT_WORKSPACE_ID
    if not valid_workspace_id(resolved):
        raise ValueError("工作区 ID 非法")
    write_current_workspace_pointer(resolved)
    settings.workspace_id = None if resolved == DEFAULT_WORKSPACE_ID else resolved
