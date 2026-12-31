from __future__ import annotations
import json
from pathlib import Path
from typing import Any
__all__ = ["JSONDecodeError", "dumps", "loads", "read", "read_object"]
JSONDecodeError = json.JSONDecodeError
def loads(text: str) -> Any:
    return json.loads(text)
def dumps(value: Any, **options: Any) -> str:
    options.setdefault("ensure_ascii", False)
    return json.dumps(value, **options)
def read(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))
def read_object(path: Path, default: dict[str, Any] | None = None) -> dict[str, Any]:
    fallback: dict[str, Any] = {} if default is None else default
    try:
        data = read(path)
    except (OSError, ValueError):
        return fallback
    return data if isinstance(data, dict) else fallback
