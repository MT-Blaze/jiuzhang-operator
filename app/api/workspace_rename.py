from __future__ import annotations
from typing import Any
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from app.api.workspaces import (
    DEFAULT_WORKSPACE_ID,
    _load_workspaces,
    _save_workspaces, )
from app.core.config import settings
from app.core.security import require_write_token
router = APIRouter(prefix="/api/workspaces", tags=["workspaces"])
class WorkspaceRenameRequest(BaseModel):
    workspace_id: str = Field(..., min_length=1, description="目标工作区ID")
    name: str = Field(..., min_length=1, max_length=40, description="新名称")
@router.post(
    "/rename",
    summary="重命名工作区（只改展示名）",
    dependencies=[Depends(require_write_token)], )
async def rename_workspace(payload: WorkspaceRenameRequest) -> dict[str, Any]:
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="工作区名称不能为空")
    if len(name) > 40:
        raise HTTPException(status_code=400, detail="工作区名称不能超过 40 个字")
    workspaces = _load_workspaces()
    entry = next((w for w in workspaces if w.get("id") == payload.workspace_id), None)
    if entry is None:
        raise HTTPException(status_code=404, detail="工作区不存在")
    entry["name"] = name
    _save_workspaces(workspaces)
    current_id = settings.workspace_id or DEFAULT_WORKSPACE_ID
    return {
        "workspace_id": payload.workspace_id,
        "name": name,
        "is_active": payload.workspace_id == current_id, }
