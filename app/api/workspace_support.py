from __future__ import annotations
import sqlite3
from pathlib import Path
from typing import Any
from fastapi import Request
from app.core.config import root_data_dir, settings
from app.core import state_store
from app.core.plugins.backend import client as backend_client
from app.core.plugins.backend import services
DEFAULT_WORKSPACE_ID = "default"
DEFAULT_WORKSPACE_NAME = "默认工作区"
PROVIDER_CAPABILITY = "bank.provider"
def _provider_id() -> str:
    return str(services.active(PROVIDER_CAPABILITY) or "")
def _bank_db_for(workspace_id: str | None) -> Path | None:
    provider_id = _provider_id()
    if not provider_id:
        return None
    base = root_data_dir()
    data_dir = base / "workspaces" / workspace_id if workspace_id else base
    banks = data_dir / "banks"
    engine = banks / f"{provider_id}.v2.db"
    return engine if engine.is_file() else banks / f"{provider_id}.db"
def _bank_question_count(workspace_id: str | None) -> int:
    path = _bank_db_for(workspace_id)
    if path is None or not path.is_file():
        return 0
    try:
        con = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    except sqlite3.Error:
        return 0
    try:
        return int(con.execute(
            "SELECT COUNT(*) FROM questions WHERE deleted_at IS NULL"
        ).fetchone()[0])
    except sqlite3.Error:
        try:
            return int(con.execute("SELECT COUNT(*) FROM questions").fetchone()[0])
        except sqlite3.Error:
            return 0
    finally:
        con.close()
def active_textbook_id(plugin_id: str) -> str:
    workspaces = _load_workspaces()
    current_id = settings.workspace_id or DEFAULT_WORKSPACE_ID
    entry = next((item for item in workspaces if item.get("id") == current_id), None)
    chosen = str((entry or {}).get("textbook_id") or "").strip()
    try:
        items = backend_client.call(PROVIDER_CAPABILITY, "textbooks")
    except Exception:  # noqa: BLE001 - 题库不可用时按「没有版本」处理
        return ""
    known = {str(item["id"]) for item in items}
    if chosen and chosen in known:
        return chosen
    return next((str(item["id"]) for item in items if item.get("is_default")), "")
def _request_port(request: Request) -> int:
    port = request.url.port
    if isinstance(port, int) and 0 < port < 65536:
        return port
    return int(settings.port)
def _provision_bank() -> int:
    if not _provider_id():
        return 0
    try:
        backend_client.call(PROVIDER_CAPABILITY, "ensure_bank")
    except Exception:  # noqa: BLE001 - 兜底：建库失败不阻断工作区操作，交由后续懒加载重试
        pass
    return _bank_question_count(settings.workspace_id)
def _workspace_config_path() -> Path:
    return root_data_dir() / "workspaces.toml"
def _load_workspaces() -> list[dict[str, Any]]:
    data = state_store.load_records(_workspace_config_path(), "workspaces")
    return [
        item
        for item in data
        if isinstance(item.get("id"), str) and item["id"] ]
def _save_workspaces(workspaces: list[dict[str, Any]]) -> None:
    rows = [item for item in workspaces if isinstance(item, dict)]
    state_store.save(_workspace_config_path(), {"workspaces": rows})
