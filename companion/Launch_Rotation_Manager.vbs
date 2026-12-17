Set WshShell = CreateObject("WScript.Shell")
WshShell.CurrentDirectory = "C:\Games\ITGmania\Data"
WshShell.Run """C:\Python314\pythonw.exe"" ""C:\Games\ITGmania\Data\rotation_gui.pyw""", 1, False
