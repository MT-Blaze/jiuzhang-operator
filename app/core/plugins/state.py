from __future__ import annotations
import hashlib
import re
import threading
from datetime import datetime
from typing import Any
from app.core import state_store
from app.core.config import current_workspace_id, workspace_storage_dir
STATE_FILENAME = "plugin_state.toml"
_lock = threading.Lock()
NICKNAME_MAX = 40
FOLDER_NAME_MAX = 24
FOLDER_MAX = 20
SIDEBAR_MAX = 200
CHILDREN_MAX = 40
_KEY_RE = re.compile(r"^(?:plugin:[a-z0-9]+(?:\.[a-z0-9-]+)+|folder:[A-Za-z0-9_-]{1,60})$")
def _now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")
def _clean_text(raw: Any, limit: int) -> str:
    return " ".join(str(raw or "").split())[:limit]
def _state_path():
    return workspace_storage_dir(current_workspace_id()) / STATE_FILENAME
def state_signature() -> str:
    path = _state_path()
    try:
        digest = hashlib.sha1(path.read_bytes()).hexdigest()[:16]
    except OSError:
        digest = "missing"
    return "%s|%s" % (path, digest)
def _load_raw() -> dict[str, Any]:
    return state_store.load_table(_state_path())
def _write(raw: dict[str, Any]) -> None:
    state_store.save(_state_path(), raw)
def _mutate(apply) -> dict[str, Any]:
    with _lock:
        raw = _load_raw()
        view = _normalize(raw)
        apply(view)
        payload = dict(raw)
        payload["disabled"] = sorted(view["disabled"])
        payload["disabled_at"] = view["disabled_at"]
        payload["nicknames"] = view["nicknames"]
        payload["sidebar"] = view["sidebar"]
        _write(payload)
        return view
def normalize_sidebar(raw: Any) -> list[dict[str, Any]]:
    if not isinstance(raw, list):
        return []
    seen: set[str] = set()
    folders = 0
    tree: list[dict[str, Any]] = []
    for item in raw[:SIDEBAR_MAX]:
        if not isinstance(item, dict):
            continue
        kind = item.get("kind")
        key = str(item.get("id") or "")
        if kind == "plugin" and _KEY_RE.fullmatch(key) and key.startswith("plugin:"):
            if key in seen:
                continue
            seen.add(key)
            tree.append({"kind": "plugin", "id": key})
        elif kind == "folder" and _KEY_RE.fullmatch(key) and key.startswith("folder:"):
            if key in seen or folders >= FOLDER_MAX:
                continue
            seen.add(key)
            folders += 1
            children: list[str] = []
            for child in (item.get("children") or [])[:CHILDREN_MAX]:
                child_key = str(child or "")
                if not _KEY_RE.fullmatch(child_key) or not child_key.startswith("plugin:"):
                    continue
                if child_key in seen:
                    continue
                seen.add(child_key)
                children.append(child_key)
            tree.append({
                "kind": "folder",
                "id": key,
                "name": _clean_text(item.get("name"), FOLDER_NAME_MAX) or "未命名文件夹",
                "children": children, })
    return tree
def prune_sidebar(tree: list[dict[str, Any]], installed: set[str]) -> list[dict[str, Any]]:
    kept: list[dict[str, Any]] = []
    for item in tree:
        if item["kind"] == "plugin":
            if item["id"].split(":", 1)[1] in installed:
                kept.append(dict(item))
            continue
        children = [child for child in item["children"] if child.split(":", 1)[1] in installed]
        if not children:
            continue
        folder = dict(item)
        folder["children"] = children
        kept.append(folder)
    return kept
def normalize_nicknames(raw: Any) -> dict[str, str]:
    if not isinstance(raw, dict):
        return {}
    out: dict[str, str] = {}
    for plugin_id, value in raw.items():
        if not isinstance(plugin_id, str) or not _KEY_RE.fullmatch(f"plugin:{plugin_id}"):
            continue
        text = _clean_text(value, NICKNAME_MAX)
        if text:
            out[plugin_id] = text
    return out
def _normalize(raw: dict[str, Any]) -> dict[str, Any]:
    disabled = {item for item in (raw.get("disabled") or []) if isinstance(item, str)}
    stamps = raw.get("disabled_at")
    disabled_at = {
        key: str(value)
        for key, value in (stamps.items() if isinstance(stamps, dict) else [])
        if isinstance(key, str) and value }
    return {
        "disabled": disabled,
        "disabled_at": disabled_at,
        "nicknames": normalize_nicknames(raw.get("nicknames")),
        "sidebar": normalize_sidebar(raw.get("sidebar")), }
def state() -> dict[str, Any]:
    return _normalize(_load_raw())
def disabled_ids() -> set[str]:
    return _normalize(_load_raw())["disabled"]
def is_enabled(plugin_id: str) -> bool:
    return plugin_id not in disabled_ids()
def set_enabled(plugin_id: str, enabled: bool) -> set[str]:
    def apply(view: dict[str, Any]) -> None:
        if enabled:
            view["disabled"].discard(plugin_id)
        else:
            view["disabled"].add(plugin_id)
            view["disabled_at"][plugin_id] = _now_iso()
    return _mutate(apply)
def set_nickname(plugin_id: str, nickname: str) -> str:
    if not isinstance(plugin_id, str) or not _KEY_RE.fullmatch("plugin:" + plugin_id):
        return ""
    text = _clean_text(nickname, NICKNAME_MAX)
    def apply(view: dict[str, Any]) -> None:
        if text:
            view["nicknames"][plugin_id] = text
        else:
            view["nicknames"].pop(plugin_id, None)
    _mutate(apply)
    return text
def set_sidebar(tree: Any) -> list[dict[str, Any]]:
    def apply(view: dict[str, Any]) -> None:
        view["sidebar"] = normalize_sidebar(tree)
    return _mutate(apply)["sidebar"]
def folder_of(tree: list[dict[str, Any]]) -> dict[str, str]:
    mapping: dict[str, str] = {}
    for item in tree:
        if item.get("kind") != "folder":
            continue
        for child in item.get("children") or []:
            mapping[child] = item["id"]
    return mapping
