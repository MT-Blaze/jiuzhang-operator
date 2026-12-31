from __future__ import annotations
from fastapi import APIRouter, Depends, Request
from app.core.security import require_write_token
from app.core.workspace.startup import host_shutdown
router = APIRouter(prefix="/api/host", tags=["system"])
@router.post(
    "/shutdown",
    summary="停止全部服务并退出底座（含插件子进程）",
    dependencies=[Depends(require_write_token)], )
async def shutdown_host(request: Request) -> dict[str, bool]:
    runtime = getattr(request.app.state, "backend_runtime", None)
    scheduled = host_shutdown.schedule(runtime)
    return {"stopping": True, "scheduled": scheduled}
