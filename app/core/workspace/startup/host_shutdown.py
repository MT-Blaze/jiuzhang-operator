from __future__ import annotations
import asyncio
import logging
import os
from typing import Any
logger = logging.getLogger("uvicorn.error")
def disabled() -> bool:
    return os.environ.get("JZO_SHUTDOWN_DISABLED", "").strip().lower() in {"1", "true", "yes", "on"}
def _exit_process() -> None:
    os._exit(0)
async def shutdown(runtime: Any, *, delay: float = 0.8, stop_timeout: float = 5.0) -> None:
    await asyncio.sleep(max(0.0, float(delay)))
    if runtime is not None:
        try:
            await asyncio.wait_for(runtime.stop_all(), timeout=stop_timeout)
        except Exception:  # noqa: BLE001 - 子服务收口失败也要退出，只留现场
            logger.exception("停服时插件子服务收口失败")
    _exit_process()
def schedule(runtime: Any, *, delay: float = 0.8) -> bool:
    if disabled():
        logger.info("停服已被 JZO_SHUTDOWN_DISABLED 禁用，仅回包")
        return False
    asyncio.get_running_loop().create_task(shutdown(runtime, delay=delay))
    return True
__all__ = ["disabled", "schedule", "shutdown"]
