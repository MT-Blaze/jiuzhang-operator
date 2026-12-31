from __future__ import annotations
from pathlib import Path, PurePosixPath
from typing import Any
from app.core import toml_io, wire
PLUGIN_MANIFEST = "plugin.toml"
LEGACY_PLUGIN_MANIFEST = "plugin.json"
SUITE_MANIFEST = "suite.toml"
LEGACY_SUITE_MANIFEST = "suite.json"
PLUGIN_MANIFESTS = (PLUGIN_MANIFEST, LEGACY_PLUGIN_MANIFEST)
SUITE_MANIFESTS = (SUITE_MANIFEST, LEGACY_SUITE_MANIFEST)
def manifest_path(folder: Path) -> Path | None:
    for name in PLUGIN_MANIFESTS:
        candidate = folder / name
        if candidate.is_file():
            return candidate
    return None
def load_manifest(folder: Path) -> dict[str, Any]:
    path = manifest_path(folder)
    if path is None:
        raise FileNotFoundError("未找到 %s" % PLUGIN_MANIFEST)
    return parse_manifest(path.read_text(encoding="utf-8"), path.suffix)
def parse_manifest(text: str, suffix: str) -> dict[str, Any]:
    data = toml_io.loads(text) if suffix == ".toml" else wire.loads(text)
    if not isinstance(data, dict):
        raise ValueError("插件清单顶层必须是表（对象）")
    return data
def normalize_manifest(folder: Path) -> dict[str, Any]:
    path = manifest_path(folder)
    if path is None:
        raise FileNotFoundError("未找到 %s" % PLUGIN_MANIFEST)
    manifest = parse_manifest(path.read_text(encoding="utf-8"), path.suffix)
    if path.name == LEGACY_PLUGIN_MANIFEST:
        toml_io.write(folder / PLUGIN_MANIFEST, manifest)
        path.unlink()
    return manifest
def suite_entry_names(entries: list[PurePosixPath]) -> list[str]:
    names = {str(entry) for entry in entries}
    return [name for name in SUITE_MANIFESTS if name in names]
def plugin_root_prefix(entries: list[PurePosixPath]) -> tuple[str, ...] | None:
    for name in PLUGIN_MANIFESTS:
        if PurePosixPath(name) in entries:
            return ()
    tops = {
        parts[0]
        for parts in (entry.parts for entry in entries)
        if parts and parts[0] != "__MACOSX" and not parts[0].startswith(".") }
    if len(tops) == 1:
        top = next(iter(tops))
        if any(PurePosixPath(top) / name in entries for name in PLUGIN_MANIFESTS):
            return (top,)
    return None
