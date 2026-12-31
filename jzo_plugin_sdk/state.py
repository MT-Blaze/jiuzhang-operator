from __future__ import annotations
from pathlib import Path
from typing import Any
from app.core import state_store
def load_table(path: Path, default: dict[str, Any] | None = None) -> dict[str, Any]:
    return state_store.load_table(Path(path), default)
def save(path: Path, value: dict[str, Any]) -> None:
    state_store.save(Path(path), value)
__all__ = ["load_table", "save"]
