"""工作区 API 的支撑函数（题库计数、工作区登记表读写、provider 解析）。

从 ``app/api/workspaces.py`` 拆出，只为压行数：路由与请求体仍留在原文件，
这里放无路由的纯辅助。口径一字不改，原模块重导出以保持既有 import 路径不变。
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from fastapi import Request

from app.core.config import root_data_dir, settings
from app.core import state_store
from app.core.plugins.backend import client as backend_client
from app.core.plugins.backend import services

DEFAULT_WORKSPACE_ID = "default"
DEFAULT_WORKSPACE_NAME = "默认工作区"
PROVIDER_CAPABILITY = "bank.provider"


def _provider_id() -> str:
    # 工作区下拉里「当前题库」显示的是**活跃 provider** 的题目数（PLUGIN_SPEC §2.6.1）。
    # 这里不写死任何插件 id——第三方题库被选为 provider 后，计数、建库、挂载都跟同一解析结果。
    return str(services.active(PROVIDER_CAPABILITY) or "")


def _bank_db_for(workspace_id: str | None) -> Path | None:
    """按工作区推导活跃题库的物理库路径，供只读计数；没装 provider 时回 None。"""
    provider_id = _provider_id()
    if not provider_id:
        return None
    base = root_data_dir()
    data_dir = base / "workspaces" / workspace_id if workspace_id else base
    banks = data_dir / "banks"
    engine = banks / f"{provider_id}.v2.db"
    return engine if engine.is_file() else banks / f"{provider_id}.db"


def _bank_question_count(workspace_id: str | None) -> int:
    """只读统计某工作区题库的题目数；库还不存在（没打开过）算 0，绝不为计数去建库。"""
    path = _bank_db_for(workspace_id)
    if path is None or not path.is_file():
        return 0
    try:
        con = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    except sqlite3.Error:
        return 0
    try:
        return int(con.execute(
            "SELECT COUNT(*) FROM questions WHERE deleted_at IS NULL"
        ).fetchone()[0])
    except sqlite3.Error:
        try:
            return int(con.execute("SELECT COUNT(*) FROM questions").fetchone()[0])
        except sqlite3.Error:
            return 0
    finally:
        con.close()


def active_textbook_id(plugin_id: str) -> str:
    """当前工作区生效的教材版本：工作区偏好优先，失效或未选时回落默认版本。

    大纲树按这个 ID 只展示对应版本的目录节点；考点并集不受影响。
    老库没有 textbooks 表时如实回空串，让调用方按「不过滤」处理。
    """
    workspaces = _load_workspaces()
    current_id = settings.workspace_id or DEFAULT_WORKSPACE_ID
    entry = next((item for item in workspaces if item.get("id") == current_id), None)
    chosen = str((entry or {}).get("textbook_id") or "").strip()
    try:
        items = backend_client.call(PROVIDER_CAPABILITY, "textbooks")
    except Exception:  # noqa: BLE001 - 题库不可用时按「没有版本」处理
        return ""
    known = {str(item["id"]) for item in items}
    if chosen and chosen in known:
        return chosen
    return next((str(item["id"]) for item in items if item.get("is_default")), "")


def _request_port(request: Request) -> int:
    """重启脚本要绑回用户当前访问的端口，不能盲信默认端口。"""
    port = request.url.port
    if isinstance(port, int) and 0 < port < 65536:
        return port
    return int(settings.port)


def _provision_bank() -> int:
    """切/建工作区后立即落地该区的题库物理库，并回其题目数。"""
    if not _provider_id():
        return 0
    try:
        backend_client.call(PROVIDER_CAPABILITY, "ensure_bank")
    except Exception:  # noqa: BLE001 - 兜底：建库失败不阻断工作区操作，交由后续懒加载重试
        pass
    return _bank_question_count(settings.workspace_id)


def _workspace_config_path() -> Path:
    """工作区登记表永远住在根 data 目录，不随当前工作区漂移。"""
    return root_data_dir() / "workspaces.toml"


def _load_workspaces() -> list[dict[str, Any]]:
    """Load workspace registry from disk.

    ``workspaces.toml`` 是人可以直接改的文件。``id`` 是工作区的身份：没有它，条目既切不过去、
    删不掉，也会在左栏下拉里挂成一行选不动的假工作区（计数还会错算成默认区的），
    所以读的时候按「是不是一个工作区」判掉；``name`` 之类展示字段缺失由调用方 ``.get()`` 兜。
    """
    data = state_store.load_records(_workspace_config_path(), "workspaces")
    return [
        item
        for item in data
        if isinstance(item.get("id"), str) and item["id"]
    ]


def _save_workspaces(workspaces: list[dict[str, Any]]) -> None:
    """Save workspace registry to disk；TOML 表数组只接受对象行，非对象条目写前剔除。"""
    rows = [item for item in workspaces if isinstance(item, dict)]
    state_store.save(_workspace_config_path(), {"workspaces": rows})
