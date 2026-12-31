from __future__ import annotations
import hashlib
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from app.core.config import plugins_dir, root_data_dir, settings, workspace_storage_dir
SQLITE_MAGIC = b"SQLite format 3\x00"
WORKSPACE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,80}$")
BACKUP_STEM_RE = re.compile(r"^(\d{8}_\d{6}_\d{3})$")
BACKUP_FILE_RE = re.compile(r"^backup_(\d{8}_\d{6}_\d{3})\.zst$")
MANIFEST_FILE_RE = re.compile(r"^manifest_(\d{8}_\d{6}_\d{3})\.(?:toml|json)$")
GLOBAL_FILES = {
    ".local_token",
    "latex_norm.db",  # 整机记号字典：非工作区数据，走 machine/ 层进包，工作区扫描不双收
    "workspaces.toml", "workspaces.json",
    "plugin_state.toml", "plugin_state.json",
    "plugin_index_cache.toml", "plugin_index_cache.json",
    "startup.toml", "startup.json",
    "capabilities.toml",
    "backup_settings.toml", "backup_settings.json",
    "deletion_audit.toml", "deletion_audit.json",
    "update_state.toml", "update_state.json", }
SECRET_FILES = {"backup.toml", "backup.json", ".env"}
HOST_ONLY_FILES = SECRET_FILES | {
    ".local_token",
    "workspaces.toml", "workspaces.json",
    "deletion_audit.toml", "deletion_audit.json",
    "current_workspace", }
WORKSPACE_SKIP_DIRS = {"workspaces", "backups", "audit", "plugins"}
SIDECAR_SUFFIXES = (".db-wal", ".db-shm", ".db-journal")
OVERLAY_PREFIX = "ws/"
OVERLAY_PLUGINS_PREFIX = OVERLAY_PREFIX + "plugins/"
OVERLAY_STATE_FILES = (
    "plugin_state.toml", "plugin_state.json",
    "startup.toml", "startup.json",
    "capabilities.toml",
    "update_state.toml", "update_state.json", )
MACHINE_PREFIX = "machine/"
MACHINE_DB_NAME = "latex_norm.db"
PLUGIN_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]{2,80}$")
class BackupError(Exception):
    """备份/快照失败；message 可直接回给前端。"""
def now_iso() -> str:
    return datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="seconds")
def stamp_now() -> str:
    current = datetime.now()
    return current.strftime("%Y%m%d_%H%M%S_") + f"{current.microsecond // 1000:03d}"
def current_workspace_id() -> str:
    return settings.workspace_id or "default"
def workspace_dir(workspace_id: str | None = None) -> Path:
    ws_id = workspace_id or current_workspace_id()
    if not WORKSPACE_ID_RE.fullmatch(ws_id):
        raise BackupError("工作区 ID 非法")
    root = root_data_dir().resolve()
    target = root if ws_id == "default" else root / "workspaces" / ws_id
    resolved = target.resolve()
    if resolved != root and root not in resolved.parents:
        raise BackupError("工作区路径越界")
    return resolved
def backup_settings_path(workspace_id: str | None = None) -> Path:
    ws_id = workspace_id or current_workspace_id()
    if not WORKSPACE_ID_RE.fullmatch(ws_id):
        raise BackupError("工作区 ID 非法")
    root = root_data_dir().resolve()
    path = (root / "workspaces" / ws_id / "backup.toml").resolve()
    if root not in path.parents:
        raise BackupError("备份配置路径越界")
    return path
def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()
def is_sqlite(path: Path) -> bool:
    try:
        with path.open("rb") as handle:
            return handle.read(len(SQLITE_MAGIC)) == SQLITE_MAGIC
    except OSError:
        return False
def _skip_name(name: str) -> bool:
    lower = name.lower()
    if lower in GLOBAL_FILES or lower in HOST_ONLY_FILES:
        return True
    if lower.endswith(".pre-restore.bak") or lower.endswith(".tmp"):
        return True
    if BACKUP_FILE_RE.match(name) or MANIFEST_FILE_RE.match(name):
        return True
    return False
def iter_workspace_files(workspace_id: str | None = None) -> list[Path]:
    root = workspace_dir(workspace_id)
    if not root.is_dir():
        return []
    skip_dirs = set(WORKSPACE_SKIP_DIRS)
    found: list[Path] = []
    for base, dirs, files in os.walk(root):
        dirs[:] = sorted(
            name for name in dirs
            if name not in skip_dirs and not name.startswith(".") )
        for name in sorted(files):
            if _skip_name(name):
                continue
            if name.endswith(SIDECAR_SUFFIXES):
                continue
            path = Path(base) / name
            try:
                resolved = path.resolve()
                resolved.relative_to(root)
            except (OSError, ValueError):
                continue
            if resolved.is_file():
                found.append(resolved)
    return found
def _relative(path: Path, workspace_id: str | None = None) -> str:
    return path.relative_to(workspace_dir(workspace_id)).as_posix()
def overlay_dir(workspace_id: str | None = None) -> Path:
    ws_id = workspace_id or current_workspace_id()
    if not WORKSPACE_ID_RE.fullmatch(ws_id):
        raise BackupError("工作区 ID 非法")
    root = root_data_dir().resolve()
    target = workspace_storage_dir(ws_id).resolve()
    if root not in target.parents:
        raise BackupError("工作区配置路径越界")
    return target
def overlay_rel(path: Path, workspace_id: str | None = None) -> str:
    return OVERLAY_PREFIX + Path(path).resolve().relative_to(overlay_dir(workspace_id)).as_posix()
def overlay_target(relative: str, workspace_id: str | None = None) -> Path:
    if isinstance(relative, str) and relative.startswith(MACHINE_PREFIX):
        return machine_target(relative)
    if not isinstance(relative, str) or not relative.startswith(OVERLAY_PREFIX):
        raise BackupError("不是覆盖层路径")
    tail = relative[len(OVERLAY_PREFIX):]
    if not tail or tail.startswith("/"):
        raise BackupError("覆盖层路径非法")
    if tail.startswith("plugins/"):
        raise BackupError("插件代码已全局化，工作区备份不再恢复插件目录")
    root = overlay_dir(workspace_id)
    target = (root / tail).resolve()
    try:
        target.relative_to(root)
    except ValueError as exc:
        raise BackupError("配置恢复目标越界") from exc
    return target
def machine_target(relative: str) -> Path:
    if not isinstance(relative, str) or not relative.startswith(MACHINE_PREFIX):
        raise BackupError("不是整机层路径")
    if relative[len(MACHINE_PREFIX):] != MACHINE_DB_NAME:
        raise BackupError("整机层只接收记号标准字典库")
    return root_data_dir().resolve() / MACHINE_DB_NAME
def iter_overlay_files(workspace_id: str | None = None) -> list[Path]:
    ws_id = workspace_id or current_workspace_id()
    root = overlay_dir(ws_id)
    found: list[tuple[str, Path]] = []
    for name in OVERLAY_STATE_FILES:
        path = root / name
        if path.is_file() and name not in SECRET_FILES:
            found.append((OVERLAY_PREFIX + name, path.resolve()))
    found.sort(key=lambda pair: pair[0])
    return [path for _, path in found]
def backup_file_plan(workspace_id: str | None = None) -> list[tuple[str, Path]]:
    ws_id = workspace_id or current_workspace_id()
    pairs = [(_relative(path, ws_id), path) for path in iter_workspace_files(ws_id)]
    pairs += [(overlay_rel(path, ws_id), path) for path in iter_overlay_files(ws_id)]
    machine = root_data_dir().resolve() / MACHINE_DB_NAME
    if machine.is_file():
        pairs.append((MACHINE_PREFIX + MACHINE_DB_NAME, machine))
    seen = {rel for rel, _ in pairs}
    if len(seen) != len(pairs):
        raise BackupError("快照内路径冲突，已拒绝备份")
    return sorted(pairs, key=lambda pair: pair[0])
def category_of(relative: str) -> tuple[str, bool]:
    if relative.startswith(OVERLAY_PLUGINS_PREFIX):
        return "plugins", False
    if relative.startswith(MACHINE_PREFIX):
        return "machine", True
    if relative.endswith(".db"):
        return "bank", True
    if relative == "uploads" or relative.startswith("uploads/"):
        return "uploads", True
    return "other", False
def default_local_dir(workspace_id: str | None = None) -> Path:
    return root_data_dir().resolve() / "backups" / (workspace_id or current_workspace_id())
def validate_local_dir(value: str | os.PathLike[str] | None, workspace_id: str | None = None) -> Path:
    raw = str(value or "").strip()
    target = Path(os.path.expandvars(os.path.expanduser(raw))) if raw else default_local_dir(workspace_id)
    if not target.is_absolute():
        raise BackupError("本地备份地址必须是绝对路径")
    try:
        resolved = target.resolve()
    except OSError as exc:
        raise BackupError(f"本地备份地址无法解析：{exc}") from exc
    plugins_root = plugins_dir().resolve()
    if resolved == plugins_root or plugins_root in resolved.parents:
        raise BackupError("本地备份地址不得落在 plugins/ 目录内")
    try:
        resolved.mkdir(parents=True, exist_ok=True)
        probe = resolved / ".jzo-write-probe"
        probe.write_bytes(b"ok")
        probe.unlink()
    except OSError as exc:
        raise BackupError(f"本地备份目录不可写：{exc}") from exc
    return resolved
