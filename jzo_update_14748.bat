@echo off
rem 九章算子底座自更新（一次性脚本，跑完自删；由用户在界面上点【更新并重启】生成）
setlocal
set "JZO_ROOT=E:\jiuzhang\jiuzhang-operator"
set "JZO_STAGE=E:\jiuzhang\jiuzhang-operator\jzo_host_update_14748"
set "JZO_PID=14748"
echo [1/4] 等待底座进程退出...
:wait_exit
set "JZO_ALIVE=0"
for /f "usebackq tokens=2 delims=," %%p in (`""%SystemRoot%\System32\tasklist.exe" /FI "PID eq %JZO_PID%" /NH /FO CSV"`) do if "%%~p"=="%JZO_PID%" set "JZO_ALIVE=1"
if "%JZO_ALIVE%"=="1" (
  "%SystemRoot%\System32\ping.exe" -n 2 127.0.0.1 >nul
  goto wait_exit
)
echo [2/4] 覆盖程序文件（保护 data\ plugins\ .venv\ .git\ dist\ __pycache__\ .system_generated\ engines\）
robocopy "%JZO_STAGE%" "%JZO_ROOT%" /E /XD "data" "plugins" ".venv" ".git" "dist" "__pycache__" ".system_generated" "engines" /XF "*.pyc" "*.pyo" /R:2 /W:2 /NFL /NDL /NJH
if errorlevel 8 (
  echo robocopy 失败（退出码 %errorlevel%），保留原文件不动，请手工检查
  goto :eof
)
echo [3/4] 重新拉起底座
cd /d "%JZO_ROOT%"
start "" "E:\jiuzhang\jiuzhang-operator\.venv\Scripts\python.exe" -m uvicorn app.main:app --host 127.0.0.1 --port 65496
echo [4/4] 清理临时文件
rmdir /S /Q "%JZO_STAGE%"
del "%~f0"
endlocal
