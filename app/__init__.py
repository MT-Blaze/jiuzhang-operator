from __future__ import annotations
import os
from pathlib import Path
__version__ = "1.3.0"
def _env_file_candidates() -> list[Path]:
    override = os.environ.get("JZO_ENV_FILE", "").strip()
    if override:
        return [Path(override)]
    from app.core.workspace_paths import (
        DEFAULT_WORKSPACE_ID,
        env_file_path_for,
        read_current_workspace_pointer, )
    workspace_id = read_current_workspace_pointer() or DEFAULT_WORKSPACE_ID
    workspace_env = env_file_path_for(workspace_id)
    if workspace_id != DEFAULT_WORKSPACE_ID or workspace_env.is_file():
        return [workspace_env]
    return [workspace_env, Path(__file__).resolve().parent.parent / ".env"]
def _load_local_env() -> None:
    for env_file in _env_file_candidates():
        try:
            lines = env_file.read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        for line in lines:
            text = line.strip()
            if not text or text.startswith("#") or "=" not in text:
                continue
            key, value = text.split("=", 1)
            key = key.strip()
            if key:
                os.environ.setdefault(key, value.strip())
_load_local_env()
