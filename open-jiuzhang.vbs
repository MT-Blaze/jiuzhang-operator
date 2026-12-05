Set sh = CreateObject("WScript.Shell")
Set http = CreateObject("MSXML2.XMLHTTP")
url = "http://127.0.0.1:65496/e"
health = "http://127.0.0.1:65496/healthz"
ok = False
On Error Resume Next
http.Open "GET", health, False
http.Send
If Err.Number = 0 And http.Status = 200 Then ok = True
Err.Clear
On Error GoTo 0
If Not ok Then
  sh.CurrentDirectory = "E:\jiuzhang\jiuzhang-operator"
  cmd = """E:\jiuzhang\jiuzhang-operator\.venv\Scripts\python.exe"" -m uvicorn app.main:app --host 127.0.0.1 --port 65496"
  sh.Run cmd, 0, False
  For i = 1 To 40
    WScript.Sleep 500
    On Error Resume Next
    http.Open "GET", health, False
    http.Send
    If Err.Number = 0 And http.Status = 200 Then ok = True
    Err.Clear
    On Error GoTo 0
    If ok Then Exit For
  Next
End If
sh.Run url, 1, False