Set sh = CreateObject("WScript.Shell")
sh.CurrentDirectory = "E:\jiuzhang\jiuzhang-operator"
cmd = """E:\jiuzhang\jiuzhang-operator\.venv\Scripts\python.exe"" -m uvicorn app.main:app --host 127.0.0.1 --port 65496"
sh.Run cmd, 0, False