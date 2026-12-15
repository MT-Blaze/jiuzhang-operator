"""插件索引缓存：保存 / 读取用户亲手拉取到的索引清单。

只做本机缓存读写，**不发起任何网络请求**。缓存服务于设置页的「检查更新」
与索引页的离线回显，数据来自用户当场点击【拉取清单】的返回。
"""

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
    """把一次成功拉取的索引落盘，供离线检查更新；失败只影响缓存，不影响拉取结果。"""
    payload = {
        "saved_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source_url": index.get("source_url", ""),
        "source_host": index.get("source_host", ""),
        "index_name": index.get("index_name", ""),
        "updated_at": index.get("updated_at", ""),
        "entries": index.get("entries") or [],
        # host 块是同一份索引文档里的底座自更新声明（PLUGIN_SPEC §1.3）：
        # 一起缓存，用户点【检查更新】时才能在离线路径上比对底座版本。
        "host": index.get("host") if isinstance(index.get("host"), dict) else None,
    }
    try:
        state_store.save(cache_path(), payload)
    except (OSError, ValueError):
        # 缓存是增强能力：磁盘只读或空间不足时，不让拉取清单本身失败。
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
                "host": payload.get("host"),
            }
        )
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
        "updated_at": parsed["updated_at"],
    }
