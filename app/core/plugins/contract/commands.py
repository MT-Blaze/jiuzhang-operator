from __future__ import annotations
from app.core import wire  # noqa: E402
import re
from typing import Any
OFFICIAL_PLUGIN_PREFIX = "org.jiuzhang."
OFFICIAL_COMMAND_PREFIX = "org.jiuzhang.action."
OFFICIAL_CATEGORIES = ("input", "process", "output", "data", "view")
MAX_COMMANDS = 32
MAX_COMMAND_ID = 96
MAX_COMMAND_TITLE = 32
MAX_COMMAND_DESCRIPTION = 160
MAX_COMMAND_RETURNS = 240
MAX_COMMAND_SEGMENTS = 8
MAX_SCHEMA_BYTES = 4096
MAX_SCHEMA_PROPERTIES = 16
MAX_SCHEMA_ENUM = 16
MAX_SCHEMA_DEPTH = 4
MAX_SCHEMA_TEXT = 120
_SCHEMA_TYPES = ("string", "number", "integer", "boolean", "array", "object")
_SCHEMA_KEYS = {
    "type", "description", "enum", "items", "properties", "required",
    "minimum", "maximum", "minLength", "maxLength", "minItems", "maxItems",
    "additionalProperties", }
_COMMAND_ID = re.compile(r"^[a-z0-9][a-z0-9_]*(?:[.-][a-z0-9_]+){2,7}$")
def _text(value: Any, limit: int) -> str:
    if not isinstance(value, str):
        return ""
    return re.sub(r"\s+", " ", value).strip()[:limit]
def _issue(plugin_id: str, command_id: str, reason: str) -> dict[str, str]:
    return {"plugin_id": plugin_id, "id": command_id, "reason": reason}
def _id_problem(command_id: str, plugin_id: str) -> str:
    if not command_id:
        return "缺少命令 id"
    if len(command_id) > MAX_COMMAND_ID:
        return f"命令 id 超过 {MAX_COMMAND_ID} 个字符"
    if _COMMAND_ID.fullmatch(command_id) is None:
        return "命令 id 必须是小写反向域名、至少三段（如 com.zhang.tidy）"
    if command_id.count(".") + 1 > MAX_COMMAND_SEGMENTS:
        return f"命令 id 最多 {MAX_COMMAND_SEGMENTS} 段"
    if command_id.startswith(OFFICIAL_PLUGIN_PREFIX):
        if not plugin_id.startswith(OFFICIAL_PLUGIN_PREFIX):
            return "官方命名空间 org.jiuzhang.* 只能由官方插件声明"
        if not command_id.startswith(OFFICIAL_COMMAND_PREFIX):
            return "官方命令必须以 org.jiuzhang.action. 开头"
        rest = command_id[len(OFFICIAL_COMMAND_PREFIX):]
        category, _, leaf = rest.partition(".")
        if category not in OFFICIAL_CATEGORIES:
            return "官方命令必须落在 input/process/output/data/view 五大分类下"
        if not leaf:
            return "官方命令缺叶子名（org.jiuzhang.action.<分类>.<动作>）"
    return ""
def _schema_text(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    return re.sub(r"\s+", " ", value).strip()[:MAX_SCHEMA_TEXT]
def _schema_problem(schema: Any, depth: int = 0) -> str:
    if not isinstance(schema, dict):
        return "参数声明必须是对象"
    if depth > MAX_SCHEMA_DEPTH:
        return f"参数声明嵌套超过 {MAX_SCHEMA_DEPTH} 层"
    unknown = sorted(set(schema) - _SCHEMA_KEYS)
    if unknown:
        return "参数声明含不支持的关键字：" + "、".join(unknown)
    schema_type = schema.get("type")
    if schema_type not in _SCHEMA_TYPES:
        return "参数声明缺 type（string/number/integer/boolean/array/object）"
    description = schema.get("description")
    if description is not None and not isinstance(description, str):
        return "参数说明必须是字符串"
    enum = schema.get("enum")
    if enum is not None:
        if not isinstance(enum, list) or not enum:
            return "enum 必须是非空数组"
        if len(enum) > MAX_SCHEMA_ENUM:
            return f"enum 最多 {MAX_SCHEMA_ENUM} 项"
        for option in enum:
            if isinstance(option, (dict, list)) or option is None:
                return "enum 的选项只能是字符串、数字或布尔值"
    for bound in ("minimum", "maximum"):
        if bound in schema and not isinstance(schema[bound], (int, float)):
            return f"{bound} 必须是数字"
    for bound in ("minLength", "maxLength", "minItems", "maxItems"):
        if bound in schema and (
            not isinstance(schema[bound], int) or isinstance(schema[bound], bool) or schema[bound] < 0 ):
            return f"{bound} 必须是非负整数"
    if "additionalProperties" in schema and schema["additionalProperties"] is not False:
        return "additionalProperties 只接受 false（参数对象一律封口）"
    if schema_type == "array":
        items = schema.get("items")
        if items is not None:
            problem = _schema_problem(items, depth + 1)
            if problem:
                return "数组元素：" + problem
    if schema_type == "object":
        properties = schema.get("properties")
        if properties is not None:
            if not isinstance(properties, dict):
                return "properties 必须是对象"
            if len(properties) > MAX_SCHEMA_PROPERTIES:
                return f"参数最多 {MAX_SCHEMA_PROPERTIES} 个"
            for name, child in properties.items():
                if not isinstance(name, str) or not name:
                    return "参数名必须是非空字符串"
                problem = _schema_problem(child, depth + 1)
                if problem:
                    return f"参数 {name}：" + problem
        required = schema.get("required")
        if required is not None:
            if not isinstance(required, list) or any(
                not isinstance(item, str) or not item for item in required ):
                return "required 必须是参数名数组"
            if len(required) != len(set(required)):
                return "required 里有重复参数名"
            if properties is not None and any(item not in properties for item in required):
                return "required 里的参数必须在 properties 中声明"
    return ""
def _sanitize_schema(schema: Any, depth: int = 0) -> dict[str, Any]:
    out: dict[str, Any] = {"type": schema["type"]}
    description = _schema_text(schema.get("description"))
    if description:
        out["description"] = description
    if "enum" in schema:
        out["enum"] = list(schema["enum"])[:MAX_SCHEMA_ENUM]
    for bound in ("minimum", "maximum", "minLength", "maxLength", "minItems", "maxItems"):
        if bound in schema:
            out[bound] = schema[bound]
    if schema["type"] == "array" and isinstance(schema.get("items"), dict):
        out["items"] = _sanitize_schema(schema["items"], depth + 1)
    if schema["type"] == "object":
        properties = schema.get("properties")
        if isinstance(properties, dict):
            out["properties"] = {
                name: _sanitize_schema(child, depth + 1) for name, child in properties.items() }
        required = schema.get("required")
        if isinstance(required, list) and required:
            out["required"] = list(required)
        out["additionalProperties"] = False
    return out
def normalize_params_schema(value: Any) -> tuple[dict[str, Any], str]:
    empty: dict[str, Any] = {
        "type": "object",
        "properties": {},
        "additionalProperties": False, }
    if value is None:
        return empty, ""
    problem = _schema_problem(value)
    if problem:
        return {}, problem
    if value["type"] != "object":
        return {}, "params_schema 顶层必须是 object"
    schema = _sanitize_schema(value)
    try:
        encoded = len(
            wire.dumps(schema, ensure_ascii=False, separators=(",", ":")).encode("utf-8") )
    except (TypeError, ValueError):
        return {}, "params_schema 无法序列化"
    if encoded > MAX_SCHEMA_BYTES:
        return {}, f"params_schema 超过 {MAX_SCHEMA_BYTES} 字节"
    return schema, ""
def normalize_commands(
    contributes: Any, plugin_id: str
) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    if contributes is None:
        return [], []
    if not isinstance(contributes, dict):
        return [], [_issue(plugin_id, "", "contributes 必须是对象")]
    raw = contributes.get("commands")
    if raw is None:
        return [], []
    if not isinstance(raw, list):
        return [], [_issue(plugin_id, "", "contributes.commands 必须是数组")]
    commands: list[dict[str, Any]] = []
    issues: list[dict[str, str]] = []
    seen: set[str] = set()
    for position, item in enumerate(raw):
        if len(commands) >= MAX_COMMANDS:
            issues.append(
                _issue(plugin_id, "", f"命令数超过 {MAX_COMMANDS} 条上限，其余已忽略") )
            break
        if not isinstance(item, dict):
            issues.append(_issue(plugin_id, "", f"第 {position + 1} 条命令不是对象"))
            continue
        command_id = item.get("id") if isinstance(item.get("id"), str) else ""
        command_id = command_id.strip()
        problem = _id_problem(command_id, plugin_id)
        if problem:
            issues.append(_issue(plugin_id, command_id[:MAX_COMMAND_ID], problem))
            continue
        if command_id in seen:
            issues.append(_issue(plugin_id, command_id, "同一插件里命令 id 重复"))
            continue
        title = _text(item.get("title"), MAX_COMMAND_TITLE)
        if not title:
            issues.append(_issue(plugin_id, command_id, "缺少 title"))
            continue
        params_schema, schema_problem = normalize_params_schema(item.get("params_schema"))
        if schema_problem:
            issues.append(_issue(plugin_id, command_id, "params_schema 不合法：" + schema_problem))
            continue
        seen.add(command_id)
        commands.append({
            "id": command_id,
            "title": title,
            "requires_user": item.get("requires_user") is True,
            "description": _text(item.get("description"), MAX_COMMAND_DESCRIPTION),
            "params_schema": params_schema,
            "returns": _text(item.get("returns"), MAX_COMMAND_RETURNS), })
    return commands, issues
def build_registry(plugins: list[dict[str, Any]]) -> dict[str, Any]:
    registry: dict[str, dict[str, Any]] = {}
    issues: list[dict[str, str]] = []
    for plugin in sorted(plugins, key=lambda item: str(item.get("id") or "")):
        if plugin.get("enabled") is False:
            continue
        plugin_id = str(plugin.get("id") or "")
        plugin_name = str(plugin.get("name") or plugin_id)
        for command in plugin.get("commands") or []:
            command_id = str(command.get("id") or "")
            if not command_id:
                continue
            if command_id in registry:
                issues.append(
                    _issue(
                        plugin_id,
                        command_id,
                        "命令 id 已被 " + registry[command_id]["plugin_id"] + " 占用", ) )
                continue
            registry[command_id] = {
                "id": command_id,
                "title": str(command.get("title") or command_id),
                "plugin_id": plugin_id,
                "plugin_name": plugin_name,
                "requires_user": command.get("requires_user") is True,
                "description": str(command.get("description") or ""),
                "params_schema": command.get("params_schema") or {
                    "type": "object",
                    "properties": {},
                    "additionalProperties": False, },
                "returns": str(command.get("returns") or ""), }
    return {
        "commands": [registry[key] for key in sorted(registry)],
        "issues": issues, }
