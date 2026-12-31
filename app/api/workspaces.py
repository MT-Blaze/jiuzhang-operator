from __future__ import annotations
import base64
import binascii
import re
import secrets
import sqlite3
from typing import Any
from fastapi import APIRouter, Body, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from app.api.workspace_support import (
    DEFAULT_WORKSPACE_ID,
    DEFAULT_WORKSPACE_NAME,
    PROVIDER_CAPABILITY,
    _bank_question_count,
    _load_workspaces,
    _provider_id,
    _provision_bank,
    _request_port,
    _save_workspaces,
    active_textbook_id, )
from app.core.workspace.startup import host_restart
from app.core.workspace.lifecycle import removal as workspace_removal
from app.core.plugins.backend import client as backend_client
from app.core.config import (
    default_database_path,
    settings,
    switch_workspace,
    workspace_storage_dir, )
from app.core.db import init_db
from app.core.security import require_write_token
from app.core.workspace.lifecycle.bootstrap import ensure_workspace_layout
router = APIRouter(prefix="/api/workspaces", tags=["workspaces"])
TEXTBOOK_ID_RE = re.compile(r"^tb_[0-9a-f]{8}$")
class WorkspaceCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, description="工作区名称")
    textbook_id: str = Field("", max_length=32, description="教材版本ID，tb_ 前缀；空串=跟随默认")
class WorkspaceTextbookRequest(BaseModel):
    workspace_id: str = Field(..., min_length=1, description="目标工作区ID")
    textbook_id: str = Field("", max_length=32, description="教材版本ID，tb_ 前缀；空串=跟随默认")
class WorkspaceSwitchRequest(BaseModel):
    workspace_id: str = Field(..., min_length=1, description="目标工作区ID")
class WorkspaceDeleteRequest(BaseModel):
    confirm: str = Field("", description="必须为「确认删除」")
class WorkspaceImportRequest(BaseModel):
    name: str = Field(..., min_length=1, description="新工作区名称")
    db_base64: str = Field(..., min_length=1, description="题库 .db 文件内容的 base64")
IMPORT_MAX_DB_BYTES = 64 * 1024 * 1024          # 单个导入库上限 64 MB
_SQLITE_MAGIC = b"SQLite format 3\x00"
_REQUIRED_TABLES = {
    "questions", "topics", "sources", "schools",
    "question_topics", "question_sources", "topic_notes", }
@router.get("", summary="列出所有工作区")
async def list_workspaces() -> dict[str, Any]:
    workspaces = _load_workspaces()
    has_default = any(w.get("id") == DEFAULT_WORKSPACE_ID for w in workspaces)
    if not has_default:
        workspaces.insert(0, {
            "id": DEFAULT_WORKSPACE_ID,
            "name": DEFAULT_WORKSPACE_NAME,
            "created_at": "system",
            "database": str(default_database_path()), })
        _save_workspaces(workspaces)
    current_id = settings.workspace_id or DEFAULT_WORKSPACE_ID
    for entry in workspaces:
        if entry.get("id") == DEFAULT_WORKSPACE_ID:
            entry["database"] = str(default_database_path())
        entry["is_active"] = entry.get("id") == current_id
        entry["question_count"] = _bank_question_count(
            None if entry.get("id") == DEFAULT_WORKSPACE_ID else entry.get("id") )
    return {
        "workspaces": workspaces,
        "current": current_id, }
@router.post("/switch", summary="切换工作区")
async def switch_workspace_endpoint(
    payload: WorkspaceSwitchRequest, request: Request,
) -> dict[str, Any]:
    workspace_id = payload.workspace_id
    workspaces = _load_workspaces()
    if workspace_id == "default":
        target = None
    else:
        workspace_ids = [w.get("id") for w in workspaces]
        if workspace_id not in workspace_ids:
            raise HTTPException(status_code=404, detail=f"工作区 {workspace_id} 不存在")
        target = workspace_id
    prepared = host_restart.prepare_restart(port=_request_port(request))
    switch_workspace(target)
    init_db()
    question_count = _provision_bank()
    if prepared is not None:
        host_restart.launch_restart(prepared)
    resolved_id = workspace_id or "default"
    resolved_name = next(
        (w.get("name") or resolved_id for w in workspaces if w.get("id") == resolved_id),
        DEFAULT_WORKSPACE_NAME if resolved_id == DEFAULT_WORKSPACE_ID else resolved_id, )
    return {
        "workspace_id": resolved_id,
        "name": resolved_name,
        "database": str(settings.database_path),
        "question_count": question_count,
        "is_active": True,
        "restarting": prepared is not None,
        "boot_id": host_restart.boot_id(), }
@router.post("", summary="创建工作区")
async def create_workspace(payload: WorkspaceCreateRequest, request: Request) -> dict[str, Any]:
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="工作区名称不能为空")
    textbook_id = (payload.textbook_id or "").strip()
    if textbook_id and TEXTBOOK_ID_RE.fullmatch(textbook_id) is None:
        raise HTTPException(status_code=400, detail="教材版本 ID 不合法")
    if textbook_id:
        try:
            known = {str(item["id"]) for item in backend_client.call(PROVIDER_CAPABILITY, "textbooks")}
        except (Exception, sqlite3.Error):
            known = set()
        if known and textbook_id not in known:
            raise HTTPException(status_code=400, detail="该教材版本不在当前题库的并集登记表里")
    workspace_id = f"ws_{secrets.token_hex(8)}"
    ensure_workspace_layout(workspace_id)
    prepared = host_restart.prepare_restart(port=_request_port(request))
    old_workspace = settings.workspace_id
    try:
        switch_workspace(workspace_id)
        init_db()
    except Exception as exc:
        switch_workspace(old_workspace)
        raise HTTPException(status_code=500, detail=f"工作区初始化失败: {exc}") from exc
    workspaces = _load_workspaces()
    entry = {
        "id": workspace_id,
        "name": name,
        "created_at": "auto",  # Would use datetime in production
        "database": str(settings.database_path), }
    if textbook_id:
        entry["textbook_id"] = textbook_id
    workspaces.append(entry)
    _save_workspaces(workspaces)
    question_count = _provision_bank()
    if prepared is not None:
        host_restart.launch_restart(prepared)
    return {
        "id": workspace_id,
        "name": name,
        "question_count": question_count,
        "switched": True,
        "restarting": prepared is not None,
        "boot_id": host_restart.boot_id(), }
@router.post("/import", summary="导入本地 .db 为一个新工作区（数据备份/恢复入口）")
async def import_workspace(payload: WorkspaceImportRequest, request: Request) -> dict[str, Any]:
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="工作区名称不能为空")
    try:
        raw = base64.b64decode(payload.db_base64, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise HTTPException(status_code=400, detail="题库数据不是合法的 base64") from exc
    if not raw:
        raise HTTPException(status_code=400, detail="题库文件为空")
    if len(raw) > IMPORT_MAX_DB_BYTES:
        raise HTTPException(status_code=413, detail="题库文件超过 64 MB 上限")
    if not raw.startswith(_SQLITE_MAGIC):
        raise HTTPException(status_code=400, detail="所选文件不是有效的 SQLite 数据库")
    workspace_id = f"ws_{secrets.token_hex(8)}"
    workspace_dir = workspace_storage_dir(workspace_id) / "banks"
    workspace_dir.mkdir(parents=True, exist_ok=True)
    db_path = workspace_dir / f"{_provider_id()}.db"
    db_path.write_bytes(raw)
    try:
        con = sqlite3.connect(db_path)
    except sqlite3.Error as exc:
        db_path.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail="数据库无法打开") from exc
    try:
        tables = {row[0] for row in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        missing = _REQUIRED_TABLES - tables
        if missing:
            raise HTTPException(
                status_code=400,
                detail="所选库缺少 core-bank 业务表：" + "、".join(sorted(missing)) + "，导入被拒绝", )
        try:
            question_count = int(con.execute("SELECT COUNT(*) FROM questions").fetchone()[0])
        except sqlite3.Error:
            question_count = 0
    except HTTPException:
        try:
            con.close()
        except sqlite3.Error:
            pass
        try:
            db_path.unlink()
        except OSError:
            pass
        for leftover in (workspace_dir, workspace_dir.parent):
            try:
                leftover.rmdir()
            except OSError:
                pass
        raise
    finally:
        try:
            con.close()
        except sqlite3.Error:
            pass
    ensure_workspace_layout(workspace_id)
    prepared = host_restart.prepare_restart(port=_request_port(request))
    switch_workspace(workspace_id)
    init_db()
    workspaces = _load_workspaces()
    workspaces.append({
        "id": workspace_id,
        "name": name,
        "created_at": "import",
        "database": str(settings.database_path), })
    _save_workspaces(workspaces)
    if prepared is not None:
        host_restart.launch_restart(prepared)
    return {
        "id": workspace_id,
        "name": name,
        "question_count": question_count,
        "switched": True,
        "restarting": prepared is not None,
        "boot_id": host_restart.boot_id(), }
@router.post("/textbook", summary="为某个工作区选定教材版本")
async def set_workspace_textbook(payload: WorkspaceTextbookRequest) -> dict[str, Any]:
    workspaces = _load_workspaces()
    entry = next((w for w in workspaces if w.get("id") == payload.workspace_id), None)
    if entry is None:
        raise HTTPException(status_code=404, detail="工作区不存在")
    textbook_id = (payload.textbook_id or "").strip()
    if textbook_id and TEXTBOOK_ID_RE.fullmatch(textbook_id) is None:
        raise HTTPException(status_code=400, detail="教材版本 ID 不合法")
    if textbook_id:
        try:
            known = {item["id"] for item in backend_client.call(PROVIDER_CAPABILITY, "textbooks")}
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if textbook_id not in known:
            raise HTTPException(status_code=400, detail="该教材版本不在当前题库的并集登记表里")
    entry["textbook_id"] = textbook_id
    _save_workspaces(workspaces)
    return {"workspace_id": payload.workspace_id, "textbook_id": textbook_id}
@router.delete(
    "/{workspace_id}",
    summary="删除工作区（整目录进系统回收站，并写审计）",
    dependencies=[Depends(require_write_token)], )
async def delete_workspace(
    workspace_id: str,
    payload: WorkspaceDeleteRequest = Body(...),
) -> dict[str, Any]:
    if payload.confirm != workspace_removal.CONFIRM_TEXT:
        raise HTTPException(status_code=400, detail="请输入「确认删除」后再执行")
    if workspace_id == "default":
        raise HTTPException(status_code=400, detail="不能删除默认工作区")
    if settings.workspace_id == workspace_id:
        raise HTTPException(status_code=400, detail="不能删除当前活跃工作区，请先切换到其他工作区")
    try:
        result = workspace_removal.recycle_workspace(workspace_id)
    except workspace_removal.WorkspaceNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except workspace_removal.WorkspaceRemovalError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    workspaces = _load_workspaces()
    remaining = [w for w in workspaces if w.get("id") != workspace_id]
    if len(remaining) != len(workspaces):
        _save_workspaces(remaining)
    return {"deleted": workspace_id, **result}
