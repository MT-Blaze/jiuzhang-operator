@echo off
rem 九章算子切库重启（一次性脚本，跑完自删；由用户确认切换工作区后生成）
setlocal
set "JZO_ROOT=E:\jiuzhang\jiuzhang-operator\tmpoq2j1f3p"
set "JZO_PID=16688"
echo [1/3] 等待底座进程退出...
:wait_exit
set "JZO_ALIVE=0"
for /f "usebackq tokens=2 delims=," %%p in (`""%SystemRoot%\System32\tasklist.exe" /FI "PID eq %JZO_PID%" /NH /FO CSV"`) do if "%%~p"=="%JZO_PID%" set "JZO_ALIVE=1"
if "%JZO_ALIVE%"=="1" (
  "%SystemRoot%\System32\ping.exe" -n 2 127.0.0.1 >nul
  goto wait_exit
)
echo [2/3] 在新工作区上重新拉起底座
cd /d "%JZO_ROOT%"
start "" "E:\jiuzhang\jiuzhang-operator\.venv\Scripts\python.exe" -m uvicorn app.main:app --host 127.0.0.1 --port 8123
echo [3/3] 清理临时脚本
del "%~f0"
endlocal
