from __future__ import annotations
import io
import locale
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path, PurePosixPath
from typing import Any
from app import __version__
from app.core import state_store
from app.core.config import current_workspace_id, plugins_dir, settings, workspace_storage_dir
from app.core.plugins.contract import manifests
from app.core.plugins.lifecycle.download import download_plugin_zip_sources
from app.core.plugins.lifecycle.install import (
    MAX_ENTRIES,
    PluginInstallError,
    _check_entry,
    replace_staged_directory,
    staged_plugin_from_zip, )
LOCAL_TZ = timezone(timedelta(hours=8))
HOST_MAX_ZIP_BYTES = 200 * 1024 * 1024
HOST_MAX_UNCOMPRESSED_BYTES = 600 * 1024 * 1024
HOST_EXCLUDED_DIRS = ("data", "plugins", ".venv", ".git", "dist", "__pycache__",
                      ".system_generated", "engines")
HOST_EXCLUDED_FILES = ("*.pyc", "*.pyo")
DATA_SUFFIXES = (".db", ".db-wal", ".db-shm", ".sqlite", ".sqlite3", ".bak", ".part")
DATA_FILENAMES = ("migration_report.toml", "migration_report.json")
PENDING_FILENAME = "update_state.toml"
STAGE_DIR_NAME = "jzo-update-stage"
HOST_REQUIRED_FILES = ("app/main.py", "static/workspace.html", "LICENSE")
_VERSION_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.-]+))?$")
_lock = threading.Lock()
_LAST_RESUME: dict[str, Any] = {"ran": False, "resumed": [], "failed": [],
                                "had_pending": False, "at": ""}
class UpdateRejected(Exception):
    def __init__(self, message: str, code: str = "rejected") -> None:
        super().__init__(message)
        self.message = message
        self.code = code
def parse_version(value: Any) -> tuple[int, int, int, str] | None:
    match = _VERSION_RE.match(str(value or "").strip())
    if match is None:
        return None
    return int(match.group(1)), int(match.group(2)), int(match.group(3)), match.group(4) or ""
def _compare_prerelease(left: str, right: str) -> int:
    if left == right:
        return 0
    if not left:
        return 1  # 正式版高于任何预发布
    if not right:
        return -1
    left_parts, right_parts = left.split("."), right.split(".")
    for index in range(max(len(left_parts), len(right_parts))):
        if index >= len(left_parts):
            return -1
        if index >= len(right_parts):
            return 1
        a, b = left_parts[index], right_parts[index]
        a_num, b_num = a.isdigit(), b.isdigit()
        if a_num and b_num:
            if int(a) != int(b):
                return -1 if int(a) < int(b) else 1
        elif a_num != b_num:
            return -1 if a_num else 1
        elif a != b:
            return -1 if a < b else 1
    return 0
def compare_versions(left: Any, right: Any) -> int | None:
    a, b = parse_version(left), parse_version(right)
    if a is None or b is None:
        return None
    for x, y in zip(a[:3], b[:3]):
        if x != y:
            return -1 if x < y else 1
    return _compare_prerelease(a[3], b[3])
def host_version() -> str:
    return str(__version__)
def host_satisfies(min_host_version: Any) -> bool:
    declared = str(min_host_version or "").strip()
    if not declared:
        return True
    verdict = compare_versions(host_version(), declared)
    return verdict is not None and verdict >= 0
def manifest_min_host(manifest: dict[str, Any]) -> str:
    engine = manifest.get("engine") if isinstance(manifest.get("engine"), dict) else {}
    candidates = [str(manifest.get("min_host_version") or "").strip(),
                  str(engine.get("host_version") or "").strip()]
    usable = [item for item in candidates if parse_version(item) is not None]
    if not usable:
        return ""
    return sorted(usable, key=lambda item: parse_version(item) or (0, 0, 0, ""))[-1]
def check_updates(index: dict[str, Any], installed: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    from app.core.plugins.registry import discover_plugins  # 局部导入：避免与插件发现互相持有
    if installed is None:
        discovered = discover_plugins()
        installed = [item for item in (discovered.get("plugins") or []) if isinstance(item, dict)]
    entries = {str(item.get("id")): item for item in (index.get("entries") or [])
               if isinstance(item, dict) and item.get("id")}
    plugins: list[dict[str, Any]] = []
    for plugin in installed:
        plugin_id = str(plugin.get("id") or "")
        local_version = str(plugin.get("version") or "")
        entry = entries.get(plugin_id)
        row: dict[str, Any] = {
            "id": plugin_id,
            "name": plugin.get("name") or plugin_id,
            "local_version": local_version,
            "remote_version": "",
            "min_host_version": "",
            "compatible": True,
            "state": "not_in_index",
            "reason": "",
            "zip_url": "",
            "mirrors": [],
            "description": str(plugin.get("description") or ""),
            "changelog": "", }
        if entry is None:
            row["reason"] = "索引里没有这个插件（本地装的，或索引未收录）"
            plugins.append(row)
            continue
        remote_version = str(entry.get("version") or "")
        row["remote_version"] = remote_version
        row["min_host_version"] = str(entry.get("min_host_version") or "")
        row["zip_url"] = str(entry.get("zip_url") or "")
        row["mirrors"] = list(entry.get("mirrors") or [])
        row["description"] = str(entry.get("description") or row["description"])
        row["changelog"] = str(entry.get("changelog") or "")
        verdict = compare_versions(remote_version, local_version)
        if verdict is None:
            row["state"] = "bad_entry"
            row["reason"] = (f"版本号写坏，无法比较：本地 {local_version or '缺'} / 远端 "
                             f"{remote_version or '缺'}")
        elif verdict <= 0:
            row["state"] = "up_to_date"
            row["reason"] = "已是最新" if verdict == 0 else "本地版本比索引更新，不降级"
        elif not host_satisfies(row["min_host_version"]):
            row["state"] = "incompatible"
            row["compatible"] = False
            row["reason"] = (f"需先更新底座：该版本要求 ≥ {row['min_host_version']}，"
                             f"当前底座 {host_version()}")
        else:
            row["state"] = "update_available"
            row["reason"] = f"{local_version} → {remote_version}"
        plugins.append(row)
    host_block = index.get("host") if isinstance(index.get("host"), dict) else None
    host_row: dict[str, Any] = {
        "current": host_version(), "available": "", "update_available": False,
        "notes": "", "reason": "索引未声明底座版本（host 块缺失或不合格）", }
    if not host_block and index.get("host_rejected"):
        host_row["reason"] = f"索引的 host 块不合格：{index['host_rejected']}"
    if host_block:
        available = str(host_block.get("version") or "")
        verdict = compare_versions(available, host_version())
        host_row["available"] = available
        host_row["notes"] = str(host_block.get("notes") or "")
        if verdict is None:
            host_row["reason"] = f"底座版本号写坏，无法比较：{available or '缺'}"
        elif verdict > 0:
            host_row["update_available"] = True
            host_row["reason"] = f"{host_version()} → {available}"
        else:
            host_row["reason"] = "底座已是最新" if verdict == 0 else "本地底座比索引更新，不降级"
    summary = {
        "checked": len(plugins),
        "update_available": sum(1 for row in plugins if row["state"] == "update_available"),
        "incompatible": sum(1 for row in plugins if row["state"] == "incompatible"),
        "up_to_date": sum(1 for row in plugins if row["state"] == "up_to_date"),
        "not_in_index": sum(1 for row in plugins if row["state"] == "not_in_index"),
        "bad_entry": sum(1 for row in plugins if row["state"] == "bad_entry"), }
    return {"host": host_row, "plugins": plugins, "summary": summary,
            "index_name": index.get("index_name") or "", "updated_at": index.get("updated_at") or ""}
def _is_data_file(path: Path) -> bool:
    return path.suffix.lower() in DATA_SUFFIXES or path.name in DATA_FILENAMES
def _local_files(root: Path) -> list[Path]:
    if not root.is_dir():
        return []
    return sorted(item for item in root.rglob("*") if item.is_file())
def _preserve_local_files(destination: Path, staged_root: Path) -> dict[str, list[str]]:
    carried: list[str] = []
    data_overridden: list[str] = []
    for source in _local_files(destination):
        relative = source.relative_to(destination)
        target = staged_root / relative
        if target.exists():
            if _is_data_file(source):
                shutil.copy2(source, target)
                data_overridden.append(relative.as_posix())
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
        carried.append(relative.as_posix())
    return {"carried": carried, "data_overridden": data_overridden}
def apply_plugin_update(entry: dict[str, Any], *, local_version: str = "",
                        data: bytes | None = None) -> dict[str, Any]:
    plugin_id = str(entry.get("id") or "")
    if not plugin_id:
        raise UpdateRejected("条目缺少 id，无法更新")
    if not host_satisfies(entry.get("min_host_version")):
        raise UpdateRejected(
            f"需先更新底座：{plugin_id} 要求 ≥ {entry.get('min_host_version')}，"
            f"当前底座 {host_version()}", code="incompatible")
    if data is None:
        zip_url = str(entry.get("zip_url") or "")
        if not zip_url:
            raise UpdateRejected(f"{plugin_id} 的条目没有 zip_url，无从下载")
        data, _used = download_plugin_zip_sources(zip_url, list(entry.get("mirrors") or []))
    with staged_plugin_from_zip(data) as (staged_root, info):
        if info.get("id") != plugin_id:
            raise UpdateRejected(f"包里的 id 与条目不符：{info.get('id')} ≠ {plugin_id}",
                                 code="id_mismatch")
        try:
            manifest = manifests.load_manifest(staged_root)
        except (OSError, ValueError) as exc:
            raise UpdateRejected(f"新包插件清单无法解析：{exc}") from exc
        required = manifest_min_host(manifest if isinstance(manifest, dict) else {})
        if not host_satisfies(required):
            raise UpdateRejected(
                f"需先更新底座：新包要求 ≥ {required}，当前底座 {host_version()}",
                code="incompatible")
        target_root = plugins_dir()
        destination = target_root / plugin_id
        if destination.exists() and (destination.is_symlink() or not destination.is_dir()):
            raise UpdateRejected(f"plugins/{plugin_id} 不是目录，拒绝覆盖")
        kept = _preserve_local_files(destination, staged_root) if destination.is_dir() else {
            "carried": [], "data_overridden": []}
        replace_staged_directory(staged_root, destination)
    return {
        "id": plugin_id,
        "from": local_version or "",
        "to": str(info.get("version") or ""),
        "preserved": kept["carried"] + kept["data_overridden"],
        "data_overridden": kept["data_overridden"],
        "min_host_version": required, }
def apply_updates(rows: list[dict[str, Any]], *, allow_download: bool = True) -> dict[str, Any]:
    updated: list[dict[str, Any]] = []
    failed: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        if row.get("state") != "update_available":
            skipped.append({"id": row.get("id"), "state": row.get("state"),
                            "reason": row.get("reason") or "不在本次更新范围"})
            continue
        if not allow_download:
            skipped.append({"id": row.get("id"), "state": "blocked",
                            "reason": "本次调用不允许出网（续更只消费本机已下载的包）"})
            continue
        try:
            result = apply_plugin_update(row, local_version=str(row.get("local_version") or ""))
        except (UpdateRejected, PluginInstallError, OSError, ValueError) as exc:
            message = getattr(exc, "message", None) or str(exc)
            failed.append({"id": row.get("id"), "reason": message})
            continue
        updated.append(result)
    return {"updated": updated, "failed": failed, "skipped": skipped}
def pending_path() -> Path:
    return workspace_storage_dir(current_workspace_id()) / PENDING_FILENAME
def _now() -> str:
    return datetime.now(LOCAL_TZ).isoformat(timespec="seconds")
def read_pending() -> dict[str, Any]:
    data = state_store.load_table(pending_path())
    rows = data.get("pending")
    pending = [row for row in rows if isinstance(row, dict) and row.get("id")] if isinstance(rows, list) else []
    return {
        "host_version": str(data.get("host_version") or ""),
        "pending": pending,
        "written_at": str(data.get("written_at") or ""), }
def write_pending(host_version_target: str = "", pending: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    payload = {
        "host_version": str(host_version_target or ""),
        "pending": [
            {"id": str(row.get("id")), "from": str(row.get("from") or ""),
             "to": str(row.get("to") or ""), "zip_path": str(row.get("zip_path") or "")}
            for row in (pending or []) if isinstance(row, dict) and row.get("id") ],
        "written_at": _now(), }
    with _lock:
        state_store.save(pending_path(), payload)
    return payload
def clear_pending() -> dict[str, Any]:
    with _lock:
        path = pending_path()
        if path.is_file():
            path.unlink()
    return read_pending()
def resume_pending() -> dict[str, Any]:
    state = read_pending()
    rows = state.get("pending") or []
    installed: list[dict[str, Any]] = []
    failed: list[dict[str, Any]] = []
    for row in rows:
        zip_path = Path(str(row.get("zip_path") or ""))
        if not zip_path.is_file():
            failed.append({"id": row.get("id"), "reason": f"本机更新包已不在：{zip_path}"})
            continue
        try:
            data = zip_path.read_bytes()
            result = apply_plugin_update({"id": row.get("id")}, local_version=str(row.get("from") or ""),
                                         data=data)
        except (UpdateRejected, PluginInstallError, OSError, ValueError) as exc:
            failed.append({"id": row.get("id"), "reason": getattr(exc, "message", None) or str(exc)})
            continue
        installed.append(result)
        try:
            zip_path.unlink()
        except OSError:
            pass
    if installed or failed:
        clear_pending()
    outcome = {"ran": True, "resumed": installed, "failed": failed,
               "had_pending": bool(rows), "at": _now()}
    _record_resume(outcome)
    return outcome
def _record_resume(outcome: dict[str, Any]) -> None:
    global _LAST_RESUME
    with _lock:
        _LAST_RESUME = dict(outcome)
def last_resume() -> dict[str, Any]:
    with _lock:
        return dict(_LAST_RESUME)
def _extract_host_zip(data: bytes, target: Path) -> Path:
    if not data:
        raise UpdateRejected("下载内容为空")
    if len(data) > HOST_MAX_ZIP_BYTES:
        raise UpdateRejected("底座包超过 200 MB 上限")
    if not zipfile.is_zipfile(io.BytesIO(data)):
        raise UpdateRejected("不是有效的 zip 文件")
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        infos = zf.infolist()
        if not infos:
            raise UpdateRejected("zip 包是空的")
        if len(infos) > MAX_ENTRIES * 4:
            raise UpdateRejected("底座包条目数异常（>8000），拒绝解压")
        entries = [_check_entry(info) for info in infos]
        total = 0
        prefix = _host_root(entries)
        for info, relative in zip(infos, entries):
            total += info.file_size
            if total > HOST_MAX_UNCOMPRESSED_BYTES:
                raise UpdateRejected("解压总量超过 600 MB 上限，疑似 zip 炸弹")
            if info.is_dir():
                continue
            stripped = relative.relative_to(*prefix) if prefix else relative
            destination = target / Path(*stripped.parts)
            destination.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info) as src, open(destination, "wb") as dst:
                shutil.copyfileobj(src, dst, length=1024 * 256)
    for required in HOST_REQUIRED_FILES:
        if not (target / required).is_file():
            raise UpdateRejected(f"包里没有 {required}，不像底座发行包，拒绝覆盖程序文件")
    return target
def _host_root(entries: list[PurePosixPath]) -> tuple[str, ...]:
    tops = {part for part in (entry.parts[0] for entry in entries if entry.parts)}
    if len(tops) == 1:
        only = next(iter(tops))
        if all(len(entry.parts) > 1 for entry in entries if entry.parts):
            return (only,)
    return ()
def build_update_script(*, root: Path, staged: Path, pid: int, port: int) -> str:
    excludes = " ".join(f'"{name}"' for name in HOST_EXCLUDED_DIRS)
    file_excludes = " ".join(f'"{pattern}"' for pattern in HOST_EXCLUDED_FILES)
    protect_hint = " ".join(name + "\\" for name in HOST_EXCLUDED_DIRS)
    python_exe = root / ".venv" / "Scripts" / "python.exe"
    lines = [
        "@echo off",
        "rem 九章算子底座自更新（一次性脚本，跑完自删；由用户在界面上点【更新并重启】生成）",
        "setlocal",
        f'set "JZO_ROOT={root}"',
        f'set "JZO_STAGE={staged}"',
        f'set "JZO_PID={pid}"',
        "echo [1/4] 等待底座进程退出...",
        ":wait_exit",
        'set "JZO_ALIVE=0"',
        r'for /f "usebackq tokens=2 delims=," %%p in (`""%SystemRoot%\System32\tasklist.exe" /FI "PID eq %JZO_PID%" /NH /FO CSV"`) do if "%%~p"=="%JZO_PID%" set "JZO_ALIVE=1"',
        'if "%JZO_ALIVE%"=="1" (',
        r'  "%SystemRoot%\System32\ping.exe" -n 2 127.0.0.1 >nul',
        "  goto wait_exit",
        ")",
        f"echo [2/4] 覆盖程序文件（保护 {protect_hint}）",
        f'robocopy "%JZO_STAGE%" "%JZO_ROOT%" /E /XD {excludes} /XF {file_excludes} /R:2 /W:2 /NFL /NDL /NJH',
        "if errorlevel 8 (",
        "  echo robocopy 失败（退出码 %errorlevel%），保留原文件不动，请手工检查",
        "  goto :eof",
        ")",
        "echo [3/4] 重新拉起底座",
        'cd /d "%JZO_ROOT%"',
        f'start "" "{python_exe}" -m uvicorn app.main:app --host 127.0.0.1 --port {port}',
        "echo [4/4] 清理临时文件",
        'rmdir /S /Q "%JZO_STAGE%"',
        'del "%~f0"',
        "endlocal",
        "", ]
    return "\r\n".join(lines)
def _batch_encoding() -> str:
    for candidate in ("mbcs", locale.getpreferredencoding(False), "utf-8"):
        if not candidate:
            continue
        try:
            "九章算子".encode(candidate)
        except (LookupError, UnicodeEncodeError):
            continue
        return candidate
    return "utf-8"
def _write_batch_script(path: Path, script: str) -> None:
    encoding = _batch_encoding()
    try:
        payload = script.encode(encoding)
    except UnicodeEncodeError:
        payload = script.encode(encoding, errors="replace")
    path.write_bytes(payload)
def prepare_host_update(host_block: dict[str, Any], *, port: int | None = None,
                        data: bytes | None = None) -> dict[str, Any]:
    if not isinstance(host_block, dict) or not host_block.get("zip_url"):
        raise UpdateRejected("索引没有可用的底座更新信息（host 块缺失或没有 zip_url）")
    available = str(host_block.get("version") or "")
    verdict = compare_versions(available, host_version())
    if verdict is None:
        raise UpdateRejected(f"底座版本号写坏，无法比较：{available or '缺'}")
    if verdict <= 0:
        raise UpdateRejected(f"当前底座 {host_version()} 不需要更新到 {available}")
    if data is None:
        data, _used = download_plugin_zip_sources(str(host_block["zip_url"]),
                                                 list(host_block.get("mirrors") or []))
    stage = Path(tempfile.gettempdir()) / f"jzo_host_update_{os.getpid()}"
    if stage.exists():
        shutil.rmtree(stage, ignore_errors=True)
    stage.mkdir(parents=True, exist_ok=True)
    _extract_host_zip(data, stage)
    script_path = Path(tempfile.gettempdir()) / f"jzo_update_{os.getpid()}.bat"
    script = build_update_script(root=Path(settings.project_root), staged=stage,
                                pid=os.getpid(), port=int(port or settings.port))
    _write_batch_script(script_path, script)
    state = read_pending()
    write_pending(host_version_target=available, pending=state.get("pending") or [])
    return {
        "version": available,
        "current": host_version(),
        "notes": str(host_block.get("notes") or ""),
        "script_path": str(script_path),
        "staged_at": str(stage),
        "excluded_dirs": list(HOST_EXCLUDED_DIRS),
        "launchable": not (Path(settings.project_root) / ".git").exists(),
        "pending_plugins": [row["id"] for row in (state.get("pending") or [])], }
def launch_host_update(script_path: str) -> dict[str, Any]:
    path = Path(script_path)
    if not path.is_file():
        raise UpdateRejected(f"更新脚本不存在：{script_path}")
    if (Path(settings.project_root) / ".git").exists():
        raise UpdateRejected("当前是开发工作树（存在 .git），拒绝自动覆盖重启；"
                             "请在装好的发行包上执行该脚本", code="dev_worktree")
    log_path = path.with_name(path.stem + ".log")
    handle = open(log_path, "ab")
    try:
        subprocess.Popen(
            ["cmd.exe", "/c", str(path)], cwd=str(Path(settings.project_root)),
            stdin=subprocess.DEVNULL, stdout=handle, stderr=subprocess.STDOUT,
            creationflags=getattr(subprocess, "DETACHED_PROCESS", 0))
    finally:
        handle.close()
    return {"launched": True, "script_path": str(path), "log_path": str(log_path)}
def terminate_self() -> None:  # pragma: no cover - 只在真机重启路径上执行
    sys.stdout.flush()
    os._exit(0)
