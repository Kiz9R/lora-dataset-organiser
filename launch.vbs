Option Explicit

Dim shell, fso, scriptDir, bootstrap, pythonw, command
Set shell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")

scriptDir = fso.GetParentFolderName(WScript.ScriptFullName)
bootstrap = fso.BuildPath(scriptDir, "launch_gui.pyw")
shell.CurrentDirectory = scriptDir

Function Quote(value)
    Quote = Chr(34) & value & Chr(34)
End Function

Function FindPythonw(shellObject, fileSystem)
    Dim result, locator, candidate, pythonRoot, folder, child
    result = ""

    On Error Resume Next
    Set locator = shellObject.Exec(shellObject.ExpandEnvironmentStrings("%ComSpec%") & " /d /c where.exe pythonw.exe")
    If Err.Number = 0 Then
        Do Until locator.StdOut.AtEndOfStream
            candidate = Trim(locator.StdOut.ReadLine)
            If fileSystem.FileExists(candidate) Then
                result = candidate
                Exit Do
            End If
        Loop
    End If
    Err.Clear

    If result = "" Then
        pythonRoot = shellObject.ExpandEnvironmentStrings("%LOCALAPPDATA%") & "\Programs\Python"
        If fileSystem.FolderExists(pythonRoot) Then
            Set folder = fileSystem.GetFolder(pythonRoot)
            For Each child In folder.SubFolders
                candidate = fileSystem.BuildPath(child.Path, "pythonw.exe")
                If fileSystem.FileExists(candidate) Then result = candidate
            Next
        End If
    End If

    If result = "" Then
        Set locator = shellObject.Exec(shellObject.ExpandEnvironmentStrings("%ComSpec%") & " /d /c where.exe pyw.exe")
        If Err.Number = 0 Then
            Do Until locator.StdOut.AtEndOfStream
                candidate = Trim(locator.StdOut.ReadLine)
                If fileSystem.FileExists(candidate) Then
                    result = candidate
                    Exit Do
                End If
            Loop
        End If
    End If
    On Error GoTo 0

    FindPythonw = result
End Function

If Not fso.FileExists(bootstrap) Then
    MsgBox "The GUI bootstrap is missing:" & vbCrLf & bootstrap, vbCritical, "LoRA Dataset Organiser"
    WScript.Quit 2
End If

pythonw = FindPythonw(shell, fso)
If pythonw = "" Then
    MsgBox "Python could not be found. Install Python 3.10 or newer, or run launch.bat for diagnostics.", vbCritical, "LoRA Dataset Organiser"
    WScript.Quit 3
End If

command = Quote(pythonw) & " " & Quote(bootstrap)
On Error Resume Next
shell.Run command, 0, False
If Err.Number <> 0 Then
    MsgBox "The application could not be launched:" & vbCrLf & Err.Description & vbCrLf & vbCrLf & "Run launch.bat for diagnostics.", vbCritical, "LoRA Dataset Organiser"
    WScript.Quit 4
End If
On Error GoTo 0
