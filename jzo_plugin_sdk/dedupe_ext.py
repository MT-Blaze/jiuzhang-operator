"""查重侧用到的 extensions 小工具：只认配图与年级两个底座条目，不解释插件私有键。"""

from __future__ import annotations

import json
from typing import Any

EXT_IMAGES_KEY = "org.jiuzhang.core-bank.images"
EXT_GRADE_KEY = "org.jiuzhang.core-bank.grade"


def extensions_to_object(raw: Any) -> dict[str, Any]:
    """``[{key,label,value}]`` / ``{key: value}`` / JSON 文本 → ``{key: value}``。"""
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
