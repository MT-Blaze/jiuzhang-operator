"""一键停服：先让插件后端收口（含本地 MinerU / VLM 子进程），再退出底座进程。

为什么不走 uvicorn 的优雅关闭：那条路会等连接排空，而老师点【退出九章】
要的是「窗口关干净、不留后台子进程」。这里复用 lifespan 的收口口径
（``runtime.stop_all``），把等待时间封顶，最后硬退。
"""

from __future__ import annotations

import asyncio
import logging
import os
from typing import Any

logger = logging.getLogger("uvicorn.error")


def disabled() -> bool:
    """测试/受控环境总闸：``JZO_SHUTDOWN_DISABLED=1`` 时只回包、不退进程。"""
    return os.environ.get("JZO_SHUTDOWN_DISABLED", "").strip().lower() in {"1", "true", "yes", "on"}


def _exit_process() -> None:
    """硬退出，供单测 patch：优雅关闭等排空，这里要的是立刻腾出端口。"""
    os._exit(0)


async def shutdown(runtime: Any, *, delay: float = 0.8, stop_timeout: float = 5.0) -> None:
    """等 HTTP 响应落地 → 停插件子服务 → 退出进程；任何异常都不许挡住退出。"""
    await asyncio.sleep(max(0.0, float(delay)))
    if runtime is not None:
        try:
            await asyncio.wait_for(runtime.stop_all(), timeout=stop_timeout)
        except Exception:  # noqa: BLE001 - 子服务收口失败也要退出，只留现场
            logger.exception("停服时插件子服务收口失败")
    _exit_process()


def schedule(runtime: Any, *, delay: float = 0.8) -> bool:
    """把停服任务挂到当前事件循环并立即返回，让路由先把响应写完。"""
    if disabled():
        logger.info("停服已被 JZO_SHUTDOWN_DISABLED 禁用，仅回包")
        return False
    asyncio.get_running_loop().create_task(shutdown(runtime, delay=delay))
    return True


__all__ = ["disabled", "schedule", "shutdown"]
