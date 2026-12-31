from __future__ import annotations
import logging
import os
import shutil
import threading
from pathlib import Path
from typing import Any
from app.core.workspace.startup import startup_prefs
from app.core.plugins import state as plugin_state
from app.core.plugins.lifecycle import update as plugin_update
from app.core.config import (
    DEFAULT_WORKSPACE_ID,
    PROJECT_ROOT,
    env_file_path,
    load_current_workspace,
    root_data_dir,
    workspace_storage_dir,
    write_current_workspace_pointer, )
from app.core.workspace_paths import read_current_workspace_pointer
logger = logging.getLogger("jzo.workspace")
LEGACY_ENV_FILE = PROJECT_ROOT / ".env"
BANKS_DIRNAME = "banks"
_lock = threading.Lock()
def _is_dev_checkout() -> bool:
    return (PROJECT_ROOT / ".git").exists()
def _isolated_run() -> bool:
    return bool(
        os.environ.get("JZO_DATA_DIR", "").strip()
        or os.environ.get("JZO_PLUGINS_DIR", "").strip() )
def _transfer(source: Path, target: Path) -> str:
    target.parent.mkdir(parents=True, exist_ok=True)
    if _is_dev_checkout():
        if source.is_dir():
            shutil.copytree(source, target)
        else:
            shutil.copy2(source, target)
        return "copy"
    shutil.move(str(source), str(target))
    return "move"
def _known_state_files() -> list[tuple[Path, Path]]:
    data = root_data_dir()
    target = workspace_storage_dir(DEFAULT_WORKSPACE_ID)
    return [
        (data / plugin_state.STATE_FILENAME, target / plugin_state.STATE_FILENAME),
        (data / startup_prefs.STATE_FILENAME, target / startup_prefs.STATE_FILENAME),
        (data / "capabilities.toml", target / "capabilities.toml"),
        (data / plugin_update.PENDING_FILENAME, target / plugin_update.PENDING_FILENAME),
        (LEGACY_ENV_FILE, target / ".env"), ]
def _migrate_legacy_state() -> list[str]:
    moved: list[str] = []
    if _isolated_run():
        return moved
    for source, target in _known_state_files():
        if not source.is_file() or target.exists():
            continue
        try:
            _transfer(source, target)
        except OSError as exc:
            logger.warning("旧状态文件迁移失败（保留原文件）：%s → %s（%s）",
                           source, target, exc)
            continue
        moved.append(source.name)
        logger.info("旧全局状态已迁入 default 工作区：%s", source.name)
    return moved
def ensure_workspace_layout(workspace_id: str) -> Path:
    root = workspace_storage_dir(workspace_id)
    root.mkdir(parents=True, exist_ok=True)
    (root / BANKS_DIRNAME).mkdir(parents=True, exist_ok=True)
    state = root / plugin_state.STATE_FILENAME
    if not state.exists():
        state.write_text("", encoding="utf-8")
    return root
def load_env_file(path: Path, *, override: bool = False) -> dict[str, str]:
    try:
        lines = Path(path).read_text(encoding="utf-8").splitlines()
    except OSError:
        return {}
    loaded: dict[str, str] = {}
    for line in lines:
        text = line.strip()
        if not text or text.startswith("#") or "=" not in text:
            continue
        key, value = text.split("=", 1)
        key = key.strip()
        if not key:
            continue
        value = value.strip()
        if override or key not in os.environ:
            os.environ[key] = value
        loaded[key] = value
    return loaded
def bootstrap() -> dict[str, Any]:
    with _lock:
        workspace_id = load_current_workspace()
        moved_state = _migrate_legacy_state()
        ensure_workspace_layout(DEFAULT_WORKSPACE_ID)
        ensure_workspace_layout(workspace_id)
        if not read_current_workspace_pointer():
            write_current_workspace_pointer(workspace_id)
        env_path = env_file_path()
        loaded_keys = load_env_file(env_path) if env_path.is_file() else {}
        return {
            "workspace_id": workspace_id,
            "state_moved": moved_state,
            "env_loaded": sorted(loaded_keys), }
