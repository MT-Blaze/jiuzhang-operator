from __future__ import annotations
import os
import re
from pathlib import Path
PROJECT_ROOT = Path(__file__).resolve().parents[1]
WORKSPACE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,80}$")
DEFAULT_WORKSPACE_ID = "default"
def resolve_plugin_state_file(root: Path | None = None) -> Path:
    override = os.environ.get("JZO_STATE_FILE")
    if override:
        return Path(override)
    data_root = Path(os.environ.get("JZO_DATA_DIR") or root or (PROJECT_ROOT / "data"))
    workspace_id = ""
    try:
        workspace_id = (data_root / "current_workspace").read_text(encoding="utf-8").strip()
    except OSError:
        workspace_id = ""
    if not WORKSPACE_ID_RE.fullmatch(workspace_id):
        workspace_id = DEFAULT_WORKSPACE_ID
    return data_root / "workspaces" / workspace_id / "plugin_state.toml"
