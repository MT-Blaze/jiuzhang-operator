from __future__ import annotations
import os
import subprocess
import sys
import tempfile
import threading
import uuid
from pathlib import Path
from typing import Any
from app.core.config import settings
from app.core.plugins.lifecycle.update import _write_batch_script
BOOT_ID = uuid.uuid4().hex
def boot_id() -> str:
    return BOOT_ID
def restart_disabled() -> bool:
    return os.environ.get("JZO_RESTART_DISABLED", "").strip().lower() in {"1", "true", "yes", "on"}
def build_restart_script(*, pid: int, root: Path, python_exe: str, host: str, port: int) -> str:
    lines = [
        "@echo off",
        "rem 九章算子切库重启（一次性脚本，跑完自删；由用户确认切换工作区后生成）",
        "setlocal",
        f'set "JZO_ROOT={root}"',
        f'set "JZO_PID={pid}"',
        "echo [1/3] 等待底座进程退出...",
        ":wait_exit",
        'set "JZO_ALIVE=0"',
        r'for /f "usebackq tokens=2 delims=," %%p in (`""%SystemRoot%\System32\tasklist.exe" /FI "PID eq %JZO_PID%" /NH /FO CSV"`) do if "%%~p"=="%JZO_PID%" set "JZO_ALIVE=1"',
        'if "%JZO_ALIVE%"=="1" (',
        r'  "%SystemRoot%\System32\ping.exe" -n 2 127.0.0.1 >nul',
        "  goto wait_exit",
        ")",
        "echo [2/3] 在新工作区上重新拉起底座",
        'cd /d "%JZO_ROOT%"',
        f'start "" "{python_exe}" -m uvicorn app.main:app --host {host} --port {int(port)}',
        "echo [3/3] 清理临时脚本",
        'del "%~f0"',
        "endlocal",
        "", ]
    return "\r\n".join(lines)
def prepare_restart(*, port: int | None = None) -> dict[str, Any] | None:
    if restart_disabled():
        return None
    root = Path(settings.project_root)
    script_path = Path(tempfile.gettempdir()) / f"jzo_restart_{os.getpid()}.bat"
    log_path = script_path.with_name(script_path.stem + ".log")
    script = build_restart_script(
        pid=os.getpid(),
        root=root,
        python_exe=sys.executable,
        host=settings.host,
        port=int(port or settings.port), )
    _write_batch_script(script_path, script)
    return {"script_path": script_path, "log_path": log_path, "root": root}
def launch_restart(prepared: dict[str, Any], *, delay: float = 1.5) -> None:
    script_path: Path = prepared["script_path"]
    log_path: Path = prepared["log_path"]
    handle = open(log_path, "ab")
    try:
        subprocess.Popen(
            ["cmd.exe", "/c", str(script_path)], cwd=str(prepared["root"]),
            stdin=subprocess.DEVNULL, stdout=handle, stderr=subprocess.STDOUT,
            creationflags=getattr(subprocess, "DETACHED_PROCESS", 0), )
    finally:
        handle.close()
    timer = threading.Timer(delay, _exit_process)
    timer.daemon = True
    timer.start()
def _exit_process() -> None:
    os._exit(0)
