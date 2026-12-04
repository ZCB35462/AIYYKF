Set shell = CreateObject("WScript.Shell")
Set files = CreateObject("Scripting.FileSystemObject")
entry = files.BuildPath(files.GetParentFolderName(WScript.ScriptFullName), "manage-serving.pyw")
shell.Run "pythonw.exe " & Chr(34) & entry & Chr(34) & " status", 0, False
