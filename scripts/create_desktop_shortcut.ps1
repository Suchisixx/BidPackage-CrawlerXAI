$DesktopPath = [Environment]::GetFolderPath("Desktop")
$ShortcutPath = Join-Path $DesktopPath "ETC Tender Intelligence.lnk"
$ProjectDir = "d:\tools\project-crawler-etc"
$TargetBat = Join-Path $ProjectDir "run_ui.bat"

$WshShell = New-Object -ComObject WScript.Shell
$Shortcut = $WshShell.CreateShortcut($ShortcutPath)
$Shortcut.TargetPath = $TargetBat
$Shortcut.WorkingDirectory = $ProjectDir
$Shortcut.WindowStyle = 7 # Minimized
$Shortcut.IconLocation = "$env:SystemRoot\System32\shell32.dll,13"
$Shortcut.Description = "Mo ung dung ETC AI Tender Intelligence"
$Shortcut.Save()

Write-Output "Created shortcut: $ShortcutPath"
