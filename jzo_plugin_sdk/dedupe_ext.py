from __future__ import annotations
import json
from typing import Any
def extensions_to_object(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    items: Any = raw
    if isinstance(raw, str):
        if not raw.strip():
            return {}
        try:
            items = json.loads(raw)
        except (ValueError, TypeError):
            return {}
    if isinstance(items, dict):
        return items
    result: dict[str, Any] = {}
    if isinstance(items, list):
        for item in items:
            if isinstance(item, dict) and isinstance(item.get("key"), str):
                result[item["key"]] = item.get("value")
    return result
def extension_entry(raw: Any, field: str) -> dict[str, Any] | None:
    for value in extensions_to_object(raw).values():
        if isinstance(value, dict) and value.get(field) not in (None, "", [], {}):
            return value
    return None
