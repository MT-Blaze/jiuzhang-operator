from __future__ import annotations
from app.core import wire  # noqa: E402
import base64
import hashlib
import shutil
import sqlite3
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator
from app.core.backup.package.files import (
    PLUGIN_ID_RE,
    SIDECAR_SUFFIXES,
    BackupError,
    backup_file_plan,
    category_of,
    current_workspace_id,
    is_sqlite,
    now_iso,
    sha256_file,
    workspace_dir, )
MANIFEST_VERSION = 1
def _jsonable(value: Any) -> Any:
    if isinstance(value, bytes):
        return {"__bytes__": base64.b64encode(value).decode("ascii")}
    return value
def sqlite_snapshot(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    src = sqlite3.connect(f"file:{source.as_posix()}?mode=ro", uri=True, timeout=15.0)
    try:
        dst = sqlite3.connect(target, timeout=15.0)
        try:
            src.backup(dst)
            dst.commit()
        finally:
            dst.close()
    finally:
        src.close()
def snapshot_workspace(workspace_id: str | None = None, stage_dir: Path | None = None) -> tuple[Path, dict[str, Any]]:
    ws_id = workspace_id or current_workspace_id()
    root = workspace_dir(ws_id)
    if not root.is_dir():
        raise BackupError("当前工作区目录不存在")
    stage = Path(stage_dir) if stage_dir else Path(tempfile.mkdtemp(prefix="jzo-backup-"))
    stage.mkdir(parents=True, exist_ok=True)
    for rel, source in backup_file_plan(ws_id):
        target = stage / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        if source.suffix.lower() == ".db" and is_sqlite(source):
            sqlite_snapshot(source, target)
        else:
            shutil.copy2(source, target)
    manifest = build_manifest(ws_id, stage)
    return stage, manifest
@contextmanager
def workspace_snapshot(workspace_id: str | None = None) -> Iterator[tuple[Path, dict[str, Any]]]:
    stage, manifest = snapshot_workspace(workspace_id)
    try:
        yield stage, manifest
    finally:
        shutil.rmtree(stage, ignore_errors=True)
def select_bank_db(stage: Path) -> Path | None:
    wanted = ""
    try:
        from app.core.plugins.backend import services
        wanted = services.resolve("bank.provider").get("plugin_id") or ""
    except Exception:  # noqa: BLE001 - 发现层异常不该阻断备份
        wanted = ""
    if wanted:
        for filename in (f"{wanted}.v2.db", f"{wanted}.db"):
            candidate = stage / "banks" / filename
            if candidate.is_file():
                return candidate
    for candidate in sorted((stage / "banks").glob("*.db")):
        if candidate.is_file():
            return candidate
    host_db = stage / "jiuzhang.db"
    if host_db.is_file():
        return host_db
    return None
def _has_questions(path: Path) -> bool:
    try:
        con = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True, timeout=10.0)
    except sqlite3.Error:
        return False
    try:
        row = con.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='questions'"
        ).fetchone()
        return row is not None
    except sqlite3.Error:
        return False
    finally:
        con.close()
def question_hashes(db_path: Path) -> tuple[int, dict[str, str], int]:
    con = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True, timeout=10.0)
    try:
        user_version = int(con.execute("PRAGMA user_version").fetchone()[0])
        if not _has_table(con, "questions"):
            return 0, {}, user_version
        columns = [row[1] for row in con.execute("PRAGMA table_info(questions)")]
        rows = con.execute("SELECT * FROM questions ORDER BY id").fetchall()
        hashes: dict[str, str] = {}
        for row in rows:
            payload = {column: _jsonable(row[index]) for index, column in enumerate(columns)}
            canonical = wire.dumps(
                payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
            ).encode("utf-8")
            hashes[str(row[columns.index("id")])] = hashlib.sha256(canonical).hexdigest()
        return len(rows), hashes, user_version
    finally:
        con.close()
def _has_table(con: sqlite3.Connection, name: str) -> bool:
    row = con.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)
    ).fetchone()
    return row is not None
def _digest_rows(rows: list[dict[str, Any]]) -> str:
    canonical = wire.dumps(rows, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
def plugins_inventory(files: list[dict[str, Any]]) -> list[dict[str, Any]]:
    groups: dict[str, list[dict[str, Any]]] = {}
    for item in files:
        if item.get("category") != "plugins":
            continue
        parts = str(item["path"]).split("/")
        if len(parts) < 4 or parts[0] != "ws" or parts[1] != "plugins":
            raise BackupError(f"插件条目路径非法：{item['path']}")
        groups.setdefault(parts[2], []).append(item)
    out: list[dict[str, Any]] = []
    for plugin_id, items in sorted(groups.items()):
        if not PLUGIN_ID_RE.fullmatch(plugin_id):
            raise BackupError(f"插件目录名非法：{plugin_id}")
        out.append({
            "id": plugin_id,
            "files": len(items),
            "bytes": sum(int(item["size"]) for item in items),
            "sha256": _digest_rows(
                [{"path": item["path"], "sha256": item["sha256"]} for item in items] ), })
    return out
def build_manifest(workspace_id: str, stage_dir: Path) -> dict[str, Any]:
    stage = Path(stage_dir)
    files: list[dict[str, Any]] = []
    for path in sorted(stage.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(stage).as_posix()
        if path.name.endswith(SIDECAR_SUFFIXES):
            continue
        category, required = category_of(rel)
        files.append({
            "path": rel,
            "size": path.stat().st_size,
            "sha256": sha256_file(path),
            "category": category,
            "required": required, })
    images = [
        {"path": item["path"], "size": item["size"], "sha256": item["sha256"]}
        for item in files if item["category"] == "uploads" ]
    images_digest = _digest_rows(images)
    bank = select_bank_db(stage)
    question_count = 0
    hashes: dict[str, str] = {}
    user_version = 0
    library: dict[str, Any] = {"plugin_id": "", "path": "", "sha256": "", "user_version": 0}
    if bank is not None and _has_questions(bank):
        question_count, hashes, user_version = question_hashes(bank)
        rel_bank = bank.relative_to(stage).as_posix()
        library = {
            "plugin_id": bank.name.removesuffix(".db").removesuffix(".v2"),
            "path": rel_bank,
            "sha256": sha256_file(bank),
            "user_version": user_version, }
    return {
        "manifest_version": MANIFEST_VERSION,
        "workspace_id": workspace_id,
        "schema_version": user_version,
        "library": library,
        "question_count": question_count,
        "question_hashes": hashes,
        "images": images,
        "images_hash": images_digest,
        "plugins": plugins_inventory(files),
        "files": files,
        "generated_at": now_iso(),
        "host_version": _host_version(),
        "package": {
            "filename": "",
            "sha256": "",
            "size": 0, }, }
def _host_version() -> str:
    try:
        from app import __version__
        return str(__version__)
    except Exception:  # noqa: BLE001 - 版本号只作附注
        return ""
def verify_manifest_hashes(manifest: dict[str, Any], root: Path) -> list[str]:
    problems: list[str] = []
    for item in manifest.get("files") or []:
        path = (Path(root) / str(item.get("path") or "")).resolve()
        try:
            path.relative_to(Path(root).resolve())
        except ValueError:
            problems.append(f"{item.get('path')}: 路径越界")
            continue
        if not path.is_file():
            problems.append(f"{item.get('path')}: 文件缺失")
            continue
        if path.stat().st_size != int(item.get("size") or 0):
            problems.append(f"{item.get('path')}: 大小不符")
            continue
        if sha256_file(path) != item.get("sha256"):
            problems.append(f"{item.get('path')}: 哈希不符")
            continue
    return problems
def manifest_question_hashes_ok(manifest: dict[str, Any], db_path: Path) -> bool:
    count, hashes, _ = question_hashes(db_path)
    return count == int(manifest.get("question_count") or 0) and hashes == (
        manifest.get("question_hashes") or {} )
