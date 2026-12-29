Option Explicit

Dim shell, fso, scriptDir, canonicalLauncher, wscriptPath, command
Set shell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")

scriptDir = fso.GetParentFolderName(WScript.ScriptFullName)
canonicalLauncher = fso.BuildPath(scriptDir, "launch.vbs")
wscriptPath = shell.ExpandEnvironmentStrings("%WINDIR%") & "\System32\wscript.exe"
command = Chr(34) & wscriptPath & Chr(34) & " //nologo " & Chr(34) & canonicalLauncher & Chr(34)

shell.Run command, 0, False
