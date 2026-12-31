from __future__ import annotations
import re
import urllib.error
import urllib.request
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlparse
from app.core import toml_io, wire
INDEX_VERSION = "1.0"
MAX_INDEX_BYTES = 512 * 1024
FETCH_TIMEOUT_SECONDS = 6.0
MAX_ENTRIES = 200
CHANGELOG_MAX_CHARS = 2000
RETIRED_INDEX_IDS = frozenset({"org.jiuzhang.bank-ui"})
_ALLOWED_SCHEMES = {"http", "https"}
_PLUGIN_ID = re.compile(r"^[a-z0-9]+(\.[a-z0-9-]+)+$")
_SEMVER = re.compile(r"^\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?$")
class IndexRejected(Exception):
    """索引地址或索引内容不可用。"""
def _require(condition: bool, message: str) -> None:
    if not condition:
        raise IndexRejected(message)
def validate_index_url(url: str) -> str:
    candidate = str(url or "").strip()
    _require(bool(candidate), "请先填入插件索引的地址")
    parsed = urlparse(candidate)
    _require(
        parsed.scheme.lower() in _ALLOWED_SCHEMES,
        "只允许 http 或 https 地址（收到：%s），不接受 file、data 等本地协议" % (parsed.scheme or "无协议头"), )
    _require(bool(parsed.hostname), "地址缺少主机名")
    _require(
        not parsed.username and not parsed.password,
        "地址里不得携带用户名或密钥，索引服务不该需要凭证", )
    return candidate
def describe_public_url(url: str) -> str:
    parsed = urlparse(url)
    return "%s://%s" % (parsed.scheme, parsed.netloc)
def _validate_download_url(value: Any, field: str, where: str) -> str | None:
    if value in (None, ""):
        return None
    if not isinstance(value, str):
        raise ValueError("%s.%s 必须是字符串" % (where, field))
    parsed = urlparse(value.strip())
    if parsed.scheme.lower() not in _ALLOWED_SCHEMES or not parsed.hostname:
        raise ValueError("%s.%s 必须是 http(s) 绝对地址" % (where, field))
    if parsed.username or parsed.password:
        raise ValueError("%s.%s 不得携带凭证" % (where, field))
    return value.strip()
def _parse_entry(entry: Any, position: int) -> dict[str, Any]:
    where = "entries[%d]" % position
    if not isinstance(entry, dict):
        raise ValueError("%s 必须是对象" % where)
    plugin_id = entry.get("id")
    if not isinstance(plugin_id, str) or _PLUGIN_ID.fullmatch(plugin_id) is None:
        raise ValueError("%s 的 id 必须是反向域名格式" % where)
    name = entry.get("name")
    if not isinstance(name, str) or not 1 <= len(name) <= 64:
        raise ValueError("%s 的 name 长度必须为 1–64" % where)
    version = entry.get("version")
    if not isinstance(version, str) or _SEMVER.fullmatch(version) is None:
        raise ValueError("%s 的 version 必须是语义化版本" % where)
    zip_url = _validate_download_url(entry.get("zip_url"), "zip_url", where)
    if zip_url is None:
        raise ValueError("%s 缺少 zip_url（插件包的下载地址）" % where)
    mirrors_raw = entry.get("mirrors", [])
    if mirrors_raw is None:
        mirrors_raw = []
    if not isinstance(mirrors_raw, list):
        raise ValueError("%s 的 mirrors 必须是数组" % where)
    mirrors = [_validate_download_url(item, "mirrors[%d]" % idx, where) for idx, item in enumerate(mirrors_raw)]
    description = entry.get("description", "")
    if not isinstance(description, str) or len(description) > 200:
        raise ValueError("%s 的 description 长度必须为 0–200" % where)
    changelog = entry.get("changelog", "")
    if not isinstance(changelog, str) or len(changelog) > CHANGELOG_MAX_CHARS:
        changelog = ""
    homepage = _validate_download_url(entry.get("homepage"), "homepage", where)
    min_host = entry.get("min_host_version")
    if isinstance(min_host, str) and _SEMVER.fullmatch(min_host) is None:
        min_host = None
    return {
        "id": plugin_id,
        "name": name,
        "version": version,
        "zip_url": zip_url,
        "mirrors": [item for item in mirrors if item],
        "description": description,
        "changelog": changelog.strip(),
        "homepage": homepage,
        "kind": entry.get("kind") if isinstance(entry.get("kind"), str) else "",
        "api_version": entry.get("api_version") if isinstance(entry.get("api_version"), str) else "",
        "min_host_version": min_host or "", }
def _parse_host_block(raw: Any) -> dict[str, Any] | None:
    if raw in (None, ""):
        return None
    if not isinstance(raw, dict):
        raise ValueError("host 必须是对象")
    version = raw.get("version")
    if not isinstance(version, str) or _SEMVER.fullmatch(version) is None:
        raise ValueError("host.version 必须是语义化版本")
    zip_url = _validate_download_url(raw.get("zip_url"), "zip_url", "host")
    if zip_url is None:
        raise ValueError("host 缺少 zip_url（底座的下载地址）")
    mirrors_raw = raw.get("mirrors", []) or []
    if not isinstance(mirrors_raw, list):
        raise ValueError("host.mirrors 必须是数组")
    mirrors = [_validate_download_url(item, "mirrors[%d]" % idx, "host") for idx, item in enumerate(mirrors_raw)]
    notes = raw.get("notes", "")
    return {
        "version": version,
        "zip_url": zip_url,
        "mirrors": [item for item in mirrors if item],
        "notes": notes if isinstance(notes, str) and len(notes) <= 500 else "", }
def parse_index(payload: Any) -> dict[str, Any]:
    _require(isinstance(payload, dict), "插件索引的顶层必须是表（对象）")
    _require(
        payload.get("index_version") == INDEX_VERSION,
        "index_version 必须为 %s（收到：%r）" % (INDEX_VERSION, payload.get("index_version")), )
    entries_raw = payload.get("entries")
    _require(isinstance(entries_raw, list), "entries 必须是数组")
    _require(len(entries_raw) <= MAX_ENTRIES, "entries 条数超过 %d 条上限" % MAX_ENTRIES)
    entries: list[dict[str, Any]] = []
    rejected: list[dict[str, str]] = []
    seen_ids: set[str] = set()
    for position, raw in enumerate(entries_raw):
        try:
            entry = _parse_entry(raw, position)
        except ValueError as exc:
            rejected.append({"position": str(position), "reason": str(exc)})
            continue
        if entry["id"] in RETIRED_INDEX_IDS:
            rejected.append({
                "position": str(position),
                "reason": "%s 已并入题库引擎，索引不再单列" % entry["id"], })
            continue
        if entry["id"] in seen_ids:
            rejected.append({"position": str(position), "reason": "%s 的 id 与前一条重复" % entry["id"]})
            continue
        seen_ids.add(entry["id"])
        entries.append(entry)
    updated_at = payload.get("updated_at")
    host_rejected = ""
    try:
        host = _parse_host_block(payload.get("host"))
    except ValueError as exc:
        host = None
        host_rejected = str(exc)
    return {
        "index_version": INDEX_VERSION,
        "index_name": payload.get("name") if isinstance(payload.get("name"), str) else "",
        "updated_at": updated_at if isinstance(updated_at, str) else "",
        "entries": entries,
        "rejected": rejected,
        "entry_count": len(entries),
        "rejected_count": len(rejected),
        "host": host,
        "host_rejected": host_rejected, }
def _fetch_once(target: str, timeout: float) -> dict[str, Any]:
    request = urllib.request.Request(
        target,
        headers={"Accept": "application/json", "User-Agent": "jiuzhang-operator/local"},
        method="GET", )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read(MAX_INDEX_BYTES + 1)
    except urllib.error.HTTPError as exc:
        raise IndexRejected("索引地址返回 HTTP %s" % exc.code) from exc
    except urllib.error.URLError as exc:
        raise IndexRejected("无法连接该地址：%s" % getattr(exc, "reason", exc)) from exc
    except Exception as exc:  # 超时、连接中断等一律降级为可读原因
        raise IndexRejected("拉取失败：%s" % exc) from exc
    _require(len(body) <= MAX_INDEX_BYTES, "索引超过 %d KB 上限" % (MAX_INDEX_BYTES // 1024))
    try:
        text = body.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise IndexRejected("该地址返回的不是 UTF-8 文本（%s）" % exc) from exc
    try:
        payload = wire.loads(text) if text.lstrip().startswith("{") else toml_io.loads(text)
    except ValueError as exc:
        raise IndexRejected("该地址返回的不是合法 TOML 或 JSON（%s）" % exc) from exc
    return parse_index(payload)
def fetch_index(url: str) -> dict[str, Any]:
    requested = validate_index_url(url)
    index = _fetch_once(requested, FETCH_TIMEOUT_SECONDS)
    source_host = describe_public_url(requested)
    index["source_url"] = requested
    index["source_host"] = source_host
    index["fetched_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    index["requested_host"] = source_host
    index["fallback_used"] = False
    index["attempts"] = [{"host": source_host, "ok": True, "reason": ""}]
    return index
