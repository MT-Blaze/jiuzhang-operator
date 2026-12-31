from __future__ import annotations
from pathlib import Path
from typing import Any
from app.core import toml_io
def load_table(path: Path, default: dict[str, Any] | None = None) -> dict[str, Any]:
    fallback: dict[str, Any] = {} if default is None else default
    if path.is_file():
        return toml_io.load(path, fallback)
    return fallback
def load_records(path: Path, key: str) -> list[dict[str, Any]]:
    if path.is_file():
        rows = toml_io.load(path, {}).get(key)
        return [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []
    return []
def save(path: Path, value: dict[str, Any]) -> None:
    toml_io.write(path, value)
