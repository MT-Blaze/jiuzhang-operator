from __future__ import annotations
import os
import re
from pathlib import Path
PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_WORKSPACE_ID = "default"
CURRENT_WORKSPACE_FILENAME = "current_workspace"
DATABASE_FILENAME = "jiuzhang.db"
WORKSPACE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,80}$")
def valid_workspace_id(value: object) -> bool:
    return isinstance(value, str) and WORKSPACE_ID_RE.fullmatch(value) is not None
def root_data_dir() -> Path:
    return Path(os.environ.get("JZO_DATA_DIR", str(PROJECT_ROOT / "data")))
def workspace_storage_dir(workspace_id: str) -> Path:
    if not valid_workspace_id(workspace_id):
        raise ValueError("工作区 ID 非法")
    return root_data_dir() / "workspaces" / workspace_id
def workspace_data_dir(workspace_id: str) -> Path:
    if workspace_id == DEFAULT_WORKSPACE_ID:
        return root_data_dir()
    return workspace_storage_dir(workspace_id)
def current_workspace_pointer_path() -> Path:
    return root_data_dir() / CURRENT_WORKSPACE_FILENAME
def read_current_workspace_pointer() -> str:
    try:
        value = current_workspace_pointer_path().read_text(encoding="utf-8").strip()
    except OSError:
        return ""
    return value if valid_workspace_id(value) else ""
def write_current_workspace_pointer(workspace_id: str) -> Path:
    if not valid_workspace_id(workspace_id):
        raise ValueError("工作区 ID 非法")
    path = current_workspace_pointer_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(workspace_id + "\n", encoding="utf-8")
    os.replace(tmp, path)
    return path
def env_file_path_for(workspace_id: str) -> Path:
    return workspace_storage_dir(workspace_id) / ".env"
