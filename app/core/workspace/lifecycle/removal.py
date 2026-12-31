from __future__ import annotations
import os
import re
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from app.core import state_store
from app.core.config import root_data_dir
AUDIT_FILENAME = "deletion_audit.toml"
CONFIRM_TEXT = "确认删除"
AUDIT_MAX_RECORDS = 500
_WORKSPACE_ID_RE = re.compile(r"^ws_[a-f0-9]{8,32}$")
_audit_lock = threading.Lock()
_LOCAL_TZ = timezone(timedelta(hours=8))
class WorkspaceRemovalError(Exception):
    """删除被拒或回收站调用失败。"""
class WorkspaceNotFound(WorkspaceRemovalError):
    pass
def now_iso() -> str:
    return datetime.now(_LOCAL_TZ).isoformat(timespec="seconds")
def workspace_path(workspace_id: str) -> Path:
    if not isinstance(workspace_id, str) or not _WORKSPACE_ID_RE.fullmatch(workspace_id):
        raise WorkspaceRemovalError("工作区 id 非法")
    root = root_data_dir().resolve()
    base = (root / "workspaces").resolve()
    target = (base / workspace_id).resolve()
    if target == base or target.parent != base:
        raise WorkspaceRemovalError("删除路径越界，已拒绝")
    try:
        target.relative_to(root)
    except ValueError as exc:
        raise WorkspaceRemovalError("删除路径越界，已拒绝") from exc
    if target.is_symlink():
        raise WorkspaceRemovalError("工作区目录是符号链接/联接点，已拒绝")
    if not target.is_dir():
        raise WorkspaceNotFound(f"工作区目录不存在：{workspace_id}")
    return target
def _shell_recycle(path: Path) -> None:
    if os.name != "nt":
        raise WorkspaceRemovalError("当前平台未提供系统回收站实现")
    import ctypes
    from ctypes import wintypes
    class SHFILEOPSTRUCTW(ctypes.Structure):
        _fields_ = [
            ("hwnd", wintypes.HWND),
            ("wFunc", wintypes.UINT),
            ("pFrom", wintypes.LPCWSTR),
            ("pTo", wintypes.LPCWSTR),
            ("fFlags", ctypes.c_ushort),
            ("fAnyOperationsAborted", wintypes.BOOL),
            ("hNameMappings", wintypes.LPVOID),
            ("lpszProgressTitle", wintypes.LPCWSTR), ]
    FO_DELETE = 3
    FOF_SILENT = 0x0004
    FOF_NOCONFIRMATION = 0x0010
    FOF_ALLOWUNDO = 0x0040
    FOF_NOERRORUI = 0x0400
    operation = SHFILEOPSTRUCTW()
    operation.hwnd = None
    operation.wFunc = FO_DELETE
    operation.pFrom = str(path) + "\0\0"
    operation.pTo = None
    operation.fFlags = FOF_SILENT | FOF_NOCONFIRMATION | FOF_ALLOWUNDO | FOF_NOERRORUI
    code = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(operation))
    if code != 0:
        raise WorkspaceRemovalError(f"系统回收站调用失败（代码 {code}）")
    if operation.fAnyOperationsAborted:
        raise WorkspaceRemovalError("回收站操作被中止")
    if path.exists():
        raise WorkspaceRemovalError("回收站未移除工作区目录")
def send_to_recycle_bin(path: Path) -> None:
    _shell_recycle(Path(path))
def audit_path() -> Path:
    return root_data_dir() / AUDIT_FILENAME
def append_audit(record: dict[str, Any]) -> Path:
    path = audit_path()
    with _audit_lock:
        records = state_store.load_records(path, "records")
        records.append(record)
        if len(records) > AUDIT_MAX_RECORDS:
            records = records[-AUDIT_MAX_RECORDS:]
        state_store.save(path, {"records": records})
    return path
def recycle_workspace(workspace_id: str) -> dict[str, Any]:
    target = workspace_path(workspace_id)
    try:
        send_to_recycle_bin(target)
    except WorkspaceRemovalError as exc:
        append_audit({
            "time": now_iso(),
            "workspace_id": workspace_id,
            "path": str(target),
            "result": "failed",
            "detail": str(exc), })
        raise
    except OSError as exc:
        append_audit({
            "time": now_iso(),
            "workspace_id": workspace_id,
            "path": str(target),
            "result": "failed",
            "detail": str(exc), })
        raise WorkspaceRemovalError(f"删除失败：{exc}") from exc
    audit = append_audit({
        "time": now_iso(),
        "workspace_id": workspace_id,
        "path": str(target),
        "result": "success", })
    return {"workspace_id": workspace_id, "path": str(target), "audit": str(audit)}
