from __future__ import annotations
import re
import shutil
from pathlib import Path
from typing import Any
from app.core.plugins.contract import manifests
from app.core.config import plugins_dir, settings
_PLUGIN_ID = re.compile(r"^[a-z0-9][a-z0-9_.-]{2,80}$")
_DB_SIDECAR_SUFFIXES = (".db-shm", ".db-wal", ".db-journal")
class PluginUninstallError(Exception):
    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status = status
def _validate_id(plugin_id: str) -> str:
    if not isinstance(plugin_id, str) or not _PLUGIN_ID.fullmatch(plugin_id):
        raise PluginUninstallError("插件 ID 非法")
    return plugin_id
def _is_within(child: Path, root: Path) -> bool:
    try:
        child.relative_to(root)
        return True
    except ValueError:
        return False
def _db_family(bank_file: Path) -> list[Path]:
    paths = [bank_file]
    for suffix in _DB_SIDECAR_SUFFIXES:
        paths.append(bank_file.with_name(bank_file.name.replace(".db", suffix)))
    return paths
def _current_workspace_bank(plugin_id: str) -> Path:
    return Path(settings.data_dir) / "banks" / f"{plugin_id}.db"
def _read_manifest(plugin_dir: Path) -> dict[str, Any]:
    try:
        manifest = manifests.load_manifest(plugin_dir)
    except (OSError, ValueError):
        return {}
    return manifest if isinstance(manifest, dict) else {}
def _declares_provider(manifest: dict[str, Any]) -> bool:
    capabilities = manifest.get("capabilities")
    return isinstance(capabilities, list) and "bank.provider" in capabilities
def uninstall_plugin(plugin_id: str, *, keep_data: bool) -> dict[str, Any]:
    _validate_id(plugin_id)
    plugins_root = plugins_dir().resolve()
    plugin_dir = (plugins_root / plugin_id).resolve()
    if not _is_within(plugin_dir, plugins_root) or plugin_dir == plugins_root:
        raise PluginUninstallError("插件路径越界")
    manifest = _read_manifest(plugin_dir)
    if manifest.get("uninstallable") is False:
        raise PluginUninstallError(
            f"「{plugin_dir.name}」是题库引擎，受保护不可卸载；如需停用请在插件控制台停用。",
            status=409, )
    provider_guarded = _declares_provider(manifest)
    keep_data = keep_data or provider_guarded
    removed_code = False
    if plugin_dir.is_dir():
        shutil.rmtree(plugin_dir)
        removed_code = True
    else:
        raise PluginUninstallError(f"插件不存在：{plugin_id}", status=404)
    removed_data: list[str] = []
    if not keep_data:
        data_root = Path(settings.data_dir).resolve()
        for path in _db_family(_current_workspace_bank(plugin_id)):
            try:
                resolved = path.resolve()
            except OSError:
                continue
            if not _is_within(resolved, data_root):
                continue
            if resolved.is_file():
                try:
                    resolved.unlink()
                    removed_data.append(str(resolved.relative_to(data_root)))
                except OSError:
                    pass
    backend_declared = isinstance(manifest.get("backend"), dict)
    return {
        "id": plugin_id,
        "uninstalled": True,
        "restart_required": backend_declared,
        "keep_data": keep_data,
        "removed_code": removed_code,
        "removed_data": removed_data,
        "provider_guarded": provider_guarded,
        "uploads_kept": True, }
