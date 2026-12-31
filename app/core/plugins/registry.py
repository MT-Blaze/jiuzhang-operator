from __future__ import annotations
import copy
import hashlib
import os
import re
import threading
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import urlsplit
from app.core import toml_io
from app.core.config import plugins_dir
from app.core.plugins import state as plugin_state
from app.core.plugins.contract import commands as command_registry
from app.core.plugins.contract import manifests, suite as plugin_suite
PROTOCOL = "jzo-plugin/1"
SUPPORTED_API_MAJOR = 1
_ASSET_ROOTS = ("dist", "webui")
_PLUGIN_ID = re.compile(r"^[a-z0-9]+(\.[a-z0-9-]+)+$")
_API_VERSION = re.compile(r"^(\d+)\.\d+$")
_SEMVER = re.compile(r"^\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?$")
_BACKEND_FACTORY = re.compile(r"^[A-Za-z_][0-9A-Za-z_]*$")
_BACKEND_API_VERSIONS = {"1.0"}
_KINDS = {"renderer", "importer", "exporter", "tool"}
_SLOTS = {
    "question.card",
    "question.detail",
    "question.paper",
    "answer.panel",
    "stage.center",
    "sidebar.right", }
_CAPABILITIES = {
    "question.render",
    "question.export",
    "question.import",
    "question.edit",
    "paper.generate",
    "handout.render",
    "bank.provider",
    "bank.dict",
    "question.norm",
    "models.catalog",  # 配置归插件卡：模型目录提供者，底座按声明读其安装目录 catalog.toml。
}
_PERMISSIONS = {
    "questions:read",
    "questions:write",
    "assets:read",
    "assets:write",
    "storage:plugin",
    "ai:invoke",
    "export:file", }
_STAGE_MODES = {"embed", "takeover", "fullscreen"}
_STAGE_MAX_TITLE = 24
_STAGE_WEIGHTS = {"light", "heavy"}
_BUS_PUBLISH = {"region.dock", "region.left", "region.right", "stage.selection",
                "editor.collect_files",
                "editor.canvas_state",
                "editor.dup_review",
                "editor.clean_review",
                "editor.clean_review_state",
                "editor.pool_review",
                "editor.batch_review",
                "editor.dup_compare",
                "editor.settings",
                "paper.config_changed"}
_BUS_SUBSCRIBE = {
    "ui.params.changed",
    "layout.changed",
    "stage.tab.activated",
    "stage.tab.opened",
    "stage.tab.closed",
    "stage.tab.sleep",
    "theme.changed",
    "question.updated",
    "basket.changed",
    "panel.button.click",
    "stage.selection",
    "system.question_updated",
    "plugin.updated",
    "editor.apply_patch",
    "system.open_editor",
    "system.pending_updated",
    "editor.collect_files",
    "editor.canvas_state",
    "editor.dup_review",
    "editor.clean_review",
    "editor.clean_review_state",
    "editor.pool_review",
    "editor.batch_review",
    "editor.dup_compare",
    "editor.settings",
    "paper.config_changed", }
_BUS_MAX_TOPICS = 16
_UI_KEY = re.compile(r"^[a-z][a-z0-9_]{0,15}$")
_UI_MAX_CONTROLS = 8
_UI_MAX_OPTIONS = 12
_UI_MAX_LABEL = 24
_UI_MAX_COMMAND = 200
_GRADE_OPTIONS = [
    {"value": "全部", "label": "全部"},
    {"value": "高一", "label": "高一"},
    {"value": "高二", "label": "高二"},
    {"value": "高三", "label": "高三"}, ]
_DIFFICULTY_OPTIONS = [
    {"value": "全部", "label": "全部"},
    {"value": "基础", "label": "基础"},
    {"value": "中档", "label": "中档"},
    {"value": "压轴", "label": "压轴"},
    {"value": "新定义", "label": "新定义"}, ]
def _ui_text(value: Any, limit: int) -> str:
    if not isinstance(value, str):
        return ""
    return re.sub(r"\s+", " ", value).strip()[:limit]
def _ui_select(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict) or raw.get("type") != "select":
        return None
    key = raw.get("id") or raw.get("key")
    if not isinstance(key, str) or _UI_KEY.fullmatch(key) is None:
        return None
    label = _ui_text(raw.get("label"), _UI_MAX_LABEL) or key
    options: list[dict[str, str]] = []
    for option in raw.get("options") or []:
        if not isinstance(option, dict):
            continue
        value = _ui_text(option.get("value"), 32)
        text = _ui_text(option.get("label"), _UI_MAX_LABEL) or value
        if value and text:
            options.append({"value": value, "label": text})
        if len(options) >= _UI_MAX_OPTIONS:
            break
    if not options:
        return None
    default = _ui_text(raw.get("default"), 32) or options[0]["value"]
    if default not in [item["value"] for item in options]:
        default = options[0]["value"]
    return {
        "id": key,
        "type": "select",
        "key": key,
        "label": label,
        "options": options,
        "default": default, }
def _ui_button(raw: Any, position: int, used_ids: set[str]) -> dict[str, Any] | None:
    if not isinstance(raw, dict) or raw.get("type") != "button":
        return None
    label = _ui_text(raw.get("label"), _UI_MAX_LABEL)
    command = _ui_text(raw.get("command"), _UI_MAX_COMMAND)
    if not label or not command:
        return None
    control_id = _ui_text(raw.get("id"), 32) or "btn_%d" % position
    if _UI_KEY.fullmatch(control_id) is None:
        control_id = "btn_%d" % position
    base = control_id
    suffix = 2
    while control_id in used_ids:
        control_id = "%s_%d" % (base, suffix)
        suffix += 1
    used_ids.add(control_id)
    return {"id": control_id, "type": "button", "label": label, "command": command}
def _normalize_ui(raw: Any, plugin_id: str, name: str) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    controls: list[dict[str, Any]] = []
    used_ids: set[str] = set()
    for position, item in enumerate(raw.get("controls") or []):
        if len(controls) >= _UI_MAX_CONTROLS:
            break
        if not isinstance(item, dict):
            continue
        if item.get("type") == "select":
            control = _ui_select(item)
            if control and control["id"] not in used_ids:
                used_ids.add(control["id"])
                controls.append(control)
        elif item.get("type") == "button":
            control = _ui_button(item, position + 1, used_ids)
            if control:
                controls.append(control)
    if not controls:
        return None
    return {
        "plugin_id": plugin_id,
        "title": _ui_text(raw.get("title"), 40) or (name + "快捷操作"),
        "hint": _ui_text(raw.get("hint"), 120)
        or "点按钮等于在对话区发送对应指令；下拉选择会同步给 AI 上下文。",
        "controls": controls,
        "panel": raw.get("panel") is not False, }
def _default_ui(plugin_id: str, name: str, kind: str, capabilities: list[str]) -> dict[str, Any]:
    controls: list[dict[str, Any]] = []
    if "question.import" in capabilities:
        controls.extend(
            [
                {
                    "id": "grade",
                    "type": "select",
                    "key": "grade",
                    "label": "年级",
                    "options": _GRADE_OPTIONS,
                    "default": "全部", },
                {
                    "id": "difficulty",
                    "type": "select",
                    "key": "difficulty",
                    "label": "难度",
                    "options": _DIFFICULTY_OPTIONS,
                    "default": "全部", },
                {
                    "id": "random_question",
                    "type": "button",
                    "label": "随机出题",
                    "command": "随机出一道题（年级：{grade}；难度：{difficulty}）", },
                {
                    "id": "list_questions",
                    "type": "button",
                    "label": "列出题库",
                    "command": "列出题库里的所有题目", },
                {
                    "id": "show_first",
                    "type": "button",
                    "label": "查看第一题",
                    "command": "渲染第一题题卡", }, ] )
    elif "question.render" in capabilities:
        controls.extend(
            [
                {
                    "id": "render_first",
                    "type": "button",
                    "label": "渲染示例题",
                    "command": "渲染一道示例题卡", },
                {
                    "id": "show_solution",
                    "type": "button",
                    "label": "查看解析",
                    "command": "查看第一题的解析", }, ] )
    elif kind == "exporter" or "question.export" in capabilities:
        controls.append(
            {
                "id": "export_pdf",
                "type": "button",
                "label": "导出 PDF",
                "command": "把当前题目导出为 PDF", } )
    else:
        controls.append(
            {
                "id": "what_can",
                "type": "button",
                "label": "这个插件能做什么",
                "command": "这个插件能做什么？", } )
    return {
        "plugin_id": plugin_id,
        "title": name + "快捷操作",
        "hint": "点按钮等于在对话区发送对应指令；下拉选择会同步给 AI 上下文。",
        "controls": controls,
        "panel": True, }
def _normalize_stage(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    mode = raw.get("mode")
    if mode not in _STAGE_MODES:
        mode = "embed"
    weight = raw.get("weight")
    if weight not in _STAGE_WEIGHTS:
        weight = "heavy"
    title = _ui_text(raw.get("title"), _STAGE_MAX_TITLE)
    priority = raw.get("priority")
    if not isinstance(priority, int) or isinstance(priority, bool):
        priority = 0
    return {
        "region": "center",
        "mode": mode,
        "weight": weight,
        "title": title,
        "priority": max(-100, min(100, priority)),
        "singleton": bool(raw.get("singleton", True)), }
def _normalize_bus(raw: Any) -> dict[str, Any]:
    subscribe = ["ui.params.changed"]
    publish = ["region.dock"]
    if isinstance(raw, dict):
        wanted_sub = raw.get("subscribe")
        if isinstance(wanted_sub, list):
            subscribe = [
                item for item in wanted_sub
                if isinstance(item, str) and item in _BUS_SUBSCRIBE
            ][:_BUS_MAX_TOPICS]
        wanted_pub = raw.get("publish")
        if isinstance(wanted_pub, list):
            publish = [
                item for item in wanted_pub
                if isinstance(item, str) and item in _BUS_PUBLISH
            ][:_BUS_MAX_TOPICS]
    return {"subscribe": subscribe, "publish": publish}
class PluginRejected(Exception):
    """清单未通过校验。"""
class PluginAssetError(Exception):
    """插件资源路径不可用。"""
def _require(condition: bool, message: str) -> None:
    if not condition:
        raise PluginRejected(message)
def _normalize_backend(plugin_dir: Path, raw: Any) -> dict[str, str] | None:
    backend_dir = plugin_dir / "backend"
    if raw is None:
        _require(not backend_dir.exists(), "存在 backend/ 但清单没有声明 [backend]")
        return None
    _require(isinstance(raw, dict), "[backend] 必须是表")
    module = raw.get("module", "backend")
    _require(isinstance(module, str) and bool(module.strip()), "backend.module 必须是非空字符串")
    relative = PurePosixPath(module)
    _require(
        not relative.is_absolute() and ".." not in relative.parts,
        "backend.module 必须是包内相对路径", )
    target = plugin_dir.joinpath(*relative.parts)
    _require(target.exists(), "backend.module 指向的目录或文件不存在")
    if target.is_dir():
        _require((target / "__init__.py").is_file(), "backend 目录缺少 __init__.py")
    else:
        _require(target.suffix == ".py", "backend.module 只接受目录或 .py 文件")
    factory = raw.get("factory", "create")
    _require(
        isinstance(factory, str) and _BACKEND_FACTORY.fullmatch(factory) is not None,
        "backend.factory 必须是合法函数名", )
    api_version = raw.get("api_version", "1.0")
    _require(
        api_version in _BACKEND_API_VERSIONS,
        "backend.api_version 只支持 " + "、".join(sorted(_BACKEND_API_VERSIONS)), )
    return {"module": module, "factory": factory, "api_version": api_version}
def _require_site_path(value: Any, label: str) -> str:
    _require(isinstance(value, str) and value.startswith("/"),
             f"{label} 必须是以 / 开头的站内路径")
    _require(not value.startswith("//"), f"{label} 不能指向外部域")
    _require("\\" not in value, f"{label} 不能包含反斜杠")
    _require(not any(ord(char) < 0x20 or ord(char) == 0x7F for char in value),
             f"{label} 不能包含控制字符")
    parts = urlsplit(value)
    _require(not parts.scheme and not parts.netloc, f"{label} 必须是站内路径")
    return value
def _normalize_dict_panels(raw: Any, capabilities: list[str]) -> list[dict[str, str]]:
    if raw is None:
        return []
    _require(isinstance(raw, list), "contributes.dict_panels 必须是数组")
    panels: list[dict[str, str]] = []
    for item in raw:
        _require(isinstance(item, dict), "dict_panels 条目必须是表")
        key = item.get("key")
        title = item.get("title")
        capability = item.get("capability")
        catalog_url = item.get("catalog_url")
        page_url = item.get("page_url")
        _require(isinstance(key, str) and bool(key) and len(key) <= 40,
                 "dict_panels.key 缺失或过长")
        _require(isinstance(title, str) and 1 <= len(title) <= 40,
                 "dict_panels.title 缺失或过长")
        _require(isinstance(capability, str) and capability in capabilities,
                 "dict_panels.capability 必须已在 capabilities 中声明")
        panel = {
            "key": key, "title": title, "capability": capability,
            "catalog_url": _require_site_path(catalog_url, "dict_panels.catalog_url"),
            "page_url": _require_site_path(page_url, "dict_panels.page_url"), }
        for optional in ("globals_url", "versions_url"):
            value = item.get(optional)
            if value is not None:
                panel[optional] = _require_site_path(value, f"dict_panels.{optional}")
        panels.append(panel)
    return panels
def validate_plugin(
    plugin_dir: Path, manifest: Any, command_issues: list[dict[str, str]] | None = None
) -> dict[str, Any]:
    _require(isinstance(manifest, dict), "插件清单必须是表（TOML 对象）")
    _require(manifest.get("schema_version") == "1.0", "schema_version 必须为 1.0")
    plugin_id = manifest.get("id")
    _require(
        isinstance(plugin_id, str) and _PLUGIN_ID.fullmatch(plugin_id) is not None,
        "id 必须是反向域名格式", )
    _require(plugin_dir.name == plugin_id, "目录名必须与 id 一致")
    name = manifest.get("name")
    _require(isinstance(name, str) and 1 <= len(name) <= 64, "name 长度必须为 1–64")
    version = manifest.get("version")
    _require(
        isinstance(version, str) and _SEMVER.fullmatch(version) is not None,
        "version 必须是语义化版本", )
    api_match = _API_VERSION.fullmatch(str(manifest.get("api_version", "")))
    _require(
        api_match is not None and int(api_match.group(1)) == SUPPORTED_API_MAJOR,
        f"api_version 主版本必须为 {SUPPORTED_API_MAJOR}.x", )
    _require(manifest.get("kind") in _KINDS, "kind 非法")
    description = manifest.get("description")
    _require(
        isinstance(description, str) and 1 <= len(description) <= 200,
        "description 长度必须为 1–200", )
    _require(manifest.get("license") == "AGPL-3.0-only", "license 必须为 AGPL-3.0-only")
    _require((plugin_dir / "LICENSE").is_file(), "缺少插件 LICENSE 文件")
    backend = _normalize_backend(plugin_dir, manifest.get("backend"))
    headless = manifest.get("headless") is True
    if headless:
        _require("stage" not in manifest and "ui" not in manifest,
                 "headless 插件不得声明 ui 或 stage")
        _require("entry" not in manifest, "headless 插件不得声明 entry")
    slots = manifest.get("slots")
    _require(
        isinstance(slots, list)
        and all(item in _SLOTS for item in slots)
        and (headless or bool(slots)),
        "slots 缺失或包含未定义插槽", )
    capabilities = manifest.get("capabilities")
    _require(
        isinstance(capabilities, list)
        and bool(capabilities)
        and all(item in _CAPABILITIES for item in capabilities),
        "capabilities 缺失或包含未定义能力", )
    permissions = manifest.get("permissions")
    _require(
        isinstance(permissions, list) and all(item in _PERMISSIONS for item in permissions),
        "permissions 包含未定义权限", )
    if manifest["kind"] == "renderer":
        _require("question.render" in capabilities, "renderer 必须声明 question.render")
    try:
        requires = plugin_suite.normalize_requires(manifest.get("requires"), plugin_id)
    except ValueError as exc:
        raise PluginRejected(str(exc)) from exc
    if "stage" in manifest:
        _require("stage.center" in slots, "声明 stage 必须同时在 slots 里带上 stage.center")
        stage = _normalize_stage(manifest.get("stage"))
    elif "stage.center" in slots:
        stage = _normalize_stage({})
    else:
        stage = None
    bus_grants = _normalize_bus(manifest.get("bus"))
    plugin_commands, rejected_commands = command_registry.normalize_commands(
        manifest.get("contributes"), plugin_id )
    if command_issues is not None:
        command_issues.extend(rejected_commands)
    entry_url = ""
    css_url = None
    if not headless:
        entry = manifest.get("entry")
        _require(isinstance(entry, dict), "entry 缺失")
        frontend = entry.get("frontend")
        _require(isinstance(frontend, str) and bool(frontend), "entry.frontend 缺失")
        relative = PurePosixPath(frontend)
        _require(
            not relative.is_absolute() and ".." not in relative.parts,
            "entry.frontend 必须是包内相对路径", )
        _require(len(relative.parts) > 1 and relative.parts[0] in _ASSET_ROOTS,
                 "entry.frontend 必须位于 dist/ 或 webui/")
        frontend_path = plugin_dir.joinpath(*relative.parts)
        _require(frontend_path.is_file(), "entry.frontend 指向的文件不存在")
        entry_url = f"/plugin-assets/{plugin_id}/{relative.as_posix()}"
        css_relative = relative.parent / "plugin.css"
        css_path = plugin_dir.joinpath(*css_relative.parts)
        if css_path.is_file():
            css_url = f"/plugin-assets/{plugin_id}/{css_relative.as_posix()}"
    ui = None if headless else _normalize_ui(manifest.get("ui"), plugin_id, name)
    if ui is None and not headless:
        ui = _default_ui(plugin_id, name, manifest["kind"], capabilities)
    return {
        "id": plugin_id,
        "name": name,
        "version": version,
        "api_version": manifest["api_version"],
        "kind": manifest["kind"],
        "description": description,
        "author": manifest.get("author"),
        "license": manifest["license"],
        "slots": slots,
        "capabilities": capabilities,
        "permissions": permissions,
        "default_view": manifest.get("default_view") is True,
        "dict_panels": _normalize_dict_panels(
            (manifest.get("contributes") or {}).get("dict_panels")
            if isinstance(manifest.get("contributes"), dict) else None,
            capabilities, ),
        "requires": requires,
        "headless": headless,
        "entry_url": entry_url,
        "css_url": css_url,
        "ui": ui,
        "stage": stage,
        "bus": bus_grants,
        "commands": plugin_commands,
        "min_host_version": (
            manifest["min_host_version"]
            if isinstance(manifest.get("min_host_version"), str)
            and _SEMVER.fullmatch(manifest["min_host_version"])
            else "" ),
        "show_in_sidebar": manifest.get("show_in_sidebar") is not False,
        "uninstallable": manifest.get("uninstallable") is not False,
        "backend": backend, }
def _sidebar_with_unlisted(tree: list[dict[str, Any]], plugin_ids: list[str]) -> list[dict[str, Any]]:
    listed = {item["id"] for item in tree if item.get("kind") == "plugin"}
    for folder in tree:
        if folder.get("kind") == "folder":
            listed.update(folder.get("children") or [])
    built = [dict(item) for item in tree]
    for plugin_id in plugin_ids:
        key = "plugin:" + plugin_id
        if key not in listed:
            built.append({"kind": "plugin", "id": key})
    return built
def _retired_plugin_ids(root: Path) -> set[str]:
    retired = {"org.jiuzhang.bank-ui"}
    if not root.is_dir():
        return retired
    for plugin_dir in root.iterdir():
        if plugin_dir.name in ("org.jiuzhang.core-bank", *retired):
            continue
        manifest = manifests.load_manifest(plugin_dir) if plugin_dir.is_dir() else None
        capabilities = (manifest or {}).get("capabilities")
        if isinstance(capabilities, list) and "bank.provider" in capabilities:
            retired.add("org.jiuzhang.core-bank")
            break
    return retired
_DISCOVERY_CACHE: dict[tuple, dict[str, Any]] = {}
_DISCOVERY_LOCK = threading.Lock()
_DISCOVERY_CACHE_MAX = 8
def _discovery_stamp(root: Path) -> tuple:
    entries: list[str] = []
    if root.is_dir():
        with os.scandir(root) as scan:
            dirs = sorted((entry for entry in scan if entry.is_dir() and not entry.name.startswith(".")),
                          key=lambda entry: entry.name)
        for entry in dirs:
            folder = Path(entry.path)
            manifest = folder / manifests.PLUGIN_MANIFEST
            if not manifest.is_file():
                manifest = folder / manifests.LEGACY_PLUGIN_MANIFEST
                if not manifest.is_file():
                    continue
            try:
                stat = manifest.stat()
                entries.append(f"{entry.name}:{stat.st_mtime_ns}:{stat.st_size}")
            except OSError:
                entries.append(f"{entry.name}:unreadable")
    return (str(root), plugin_state.state_signature(), tuple(entries))
def discover_plugins() -> dict[str, Any]:
    plugins: list[dict[str, Any]] = []
    rejected: list[dict[str, str]] = []
    command_issues: list[dict[str, str]] = []
    root = plugins_dir()
    cache_key = _discovery_stamp(root)
    with _DISCOVERY_LOCK:
        cached = _DISCOVERY_CACHE.get(cache_key)
    if cached is not None:
        return copy.deepcopy(cached)
    fingerprint: list[str] = []
    prefs = plugin_state.state()
    disabled = prefs["disabled"]
    retired = _retired_plugin_ids(root)
    if root.is_dir():
        for plugin_dir in sorted(root.iterdir(), key=lambda item: item.name):
            if not plugin_dir.is_dir() or plugin_dir.name.startswith("."):
                continue
            if plugin_dir.name in retired:
                continue
            manifest_path = manifests.manifest_path(plugin_dir)
            if manifest_path is None:
                continue
            try:
                stat = manifest_path.stat()
                fingerprint.append(
                    f"{plugin_dir.name}:{stat.st_mtime_ns}:{stat.st_size}" )
            except OSError:
                fingerprint.append(f"{plugin_dir.name}:unreadable")
            try:
                manifest = manifests.load_manifest(plugin_dir)
                info = validate_plugin(plugin_dir, manifest, command_issues)
                info["enabled"] = info["id"] not in disabled
                info["nickname"] = prefs["nicknames"].get(info["id"], "")
                info["disabled_at"] = prefs["disabled_at"].get(info["id"], "")
                plugins.append(info)
            except (PluginRejected, OSError, ValueError) as exc:
                rejected.append({"id": plugin_dir.name, "reason": str(exc)})
    blocked = plugin_suite.dependency_report(plugins, set(disabled))
    for info in plugins:
        problem = blocked.get(info["id"])
        info["dependency_blocked"] = problem is not None
        info["missing_requires"] = (
            sorted(set(problem["missing"]) | set(problem["disabled"]) | set(problem["blocked"]))
            if problem else [] )
        info["dependency_error"] = (
            plugin_suite.dependency_message(info["id"], problem) if problem else "" )
        if problem:
            info["enabled"] = False
    sidebar_ids = [info["id"] for info in plugins if info["show_in_sidebar"]]
    sidebar = plugin_state.prune_sidebar(prefs["sidebar"], set(sidebar_ids))
    tree = _sidebar_with_unlisted(sidebar, sidebar_ids)
    parents = plugin_state.folder_of(tree)
    for info in plugins:
        info["folder_id"] = parents.get("plugin:" + info["id"], "")
    fingerprint.append("disabled:" + ",".join(sorted(disabled)))
    fingerprint.append("nick:" + toml_io.dumps({"values": prefs["nicknames"]}))
    fingerprint.append("side:" + toml_io.dumps({"tree": tree}))
    signature = hashlib.sha256("\n".join(fingerprint).encode("utf-8")).hexdigest()[:16]
    registry = command_registry.build_registry(plugins)
    result = {
        "protocol": PROTOCOL,
        "plugins": plugins,
        "rejected": rejected,
        "sidebar": tree,
        "commands": registry["commands"],
        "commands_rejected": command_issues + registry["issues"],
        "dependency_blocked": [
            {
                "id": info["id"],
                "name": info["name"],
                "missing_requires": info["missing_requires"],
                "reason": info["dependency_error"], }
            for info in plugins if info["dependency_blocked"] ],
        "sidebar_customized": bool(sidebar),
        "signature": signature, }
    with _DISCOVERY_LOCK:
        if len(_DISCOVERY_CACHE) >= _DISCOVERY_CACHE_MAX:
            _DISCOVERY_CACHE.clear()
        _DISCOVERY_CACHE[cache_key] = copy.deepcopy(result)
    return result
def resolve_plugin_asset(plugin_id: str, asset_path: str) -> Path:
    if not plugin_id or _PLUGIN_ID.fullmatch(plugin_id) is None:
        raise PluginAssetError("插件 ID 非法")
    package_root = (plugins_dir() / plugin_id).resolve()
    if not any((package_root / root).is_dir() for root in _ASSET_ROOTS):
        raise PluginAssetError("插件不存在")
    relative = PurePosixPath(asset_path.replace("\\", "/"))
    if not relative.parts or relative.is_absolute() or ".." in relative.parts:
        raise PluginAssetError("插件资源路径非法")
    if relative.parts[0] not in _ASSET_ROOTS:
        raise PluginAssetError("只允许访问插件的 dist/ 或 webui/ 资源")
    walk = package_root
    for part in relative.parts:
        walk = walk / part
        if walk.is_symlink():
            raise PluginAssetError("插件包内不得包含符号链接")
    target = walk.resolve()
    try:
        target.relative_to(package_root)
    except ValueError as exc:
        raise PluginAssetError("插件资源路径越界") from exc
    if not target.is_file():
        raise PluginAssetError("插件资源不存在")
    return target
