"""底座级停机端点：老师在工作台左栏点【退出九章】时调用。

写操作，照旧挂一次性令牌；真正停机在后台任务里做，先把响应写完再退进程。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from app.core.security import require_write_token
from app.core.workspace.startup import host_shutdown

router = APIRouter(prefix="/api/host", tags=["system"])


@router.post(
    "/shutdown",
    summary="停止全部服务并退出底座（含插件子进程）",
    dependencies=[Depends(require_write_token)],
)
async def shutdown_host(request: Request) -> dict[str, bool]:
    """调度停服；``scheduled=false`` 表示被环境总闸挡下，服务仍在运行。"""
    runtime = getattr(request.app.state, "backend_runtime", None)
    scheduled = host_shutdown.schedule(runtime)
    return {"stopping": True, "scheduled": scheduled}
