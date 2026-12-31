from __future__ import annotations
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from app.core import state_store
from app.core.config import root_data_dir
from app.core.plugins.index import catalog as plugin_index
CACHE_FILENAME = "plugin_index_cache.toml"
def cache_path() -> Path:
    return root_data_dir() / CACHE_FILENAME
def save_index_cache(index: dict[str, Any]) -> None:
    payload = {
        "saved_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source_url": index.get("source_url", ""),
        "source_host": index.get("source_host", ""),
        "index_name": index.get("index_name", ""),
        "updated_at": index.get("updated_at", ""),
        "entries": index.get("entries") or [],
        "host": index.get("host") if isinstance(index.get("host"), dict) else None, }
    try:
        state_store.save(cache_path(), payload)
    except (OSError, ValueError):
        return
def load_index_cache() -> dict[str, Any] | None:
    payload = state_store.load_table(cache_path(), None)
    if not payload:
        return None
    entries = payload.get("entries")
    if not isinstance(entries, list):
        return None
    try:
        parsed = plugin_index.parse_index(
            {
                "index_version": plugin_index.INDEX_VERSION,
                "name": payload.get("index_name", ""),
                "updated_at": payload.get("updated_at", ""),
                "entries": entries,
                "host": payload.get("host"), } )
    except (plugin_index.IndexRejected, ValueError):
        return None
    return {
        "entries": parsed["entries"],
        "host": parsed.get("host"),
        "host_rejected": parsed.get("host_rejected", ""),
        "source_host": str(payload.get("source_host") or ""),
        "source_url": str(payload.get("source_url") or ""),
        "saved_at": str(payload.get("saved_at") or ""),
        "index_name": parsed["index_name"],
        "updated_at": parsed["updated_at"], }
