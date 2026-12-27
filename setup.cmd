@echo off
setlocal
cd /d "%~dp0"
where ffmpeg >nul 2>&1 || goto missing
where ffprobe >nul 2>&1 || goto missing
where ollama >nul 2>&1 || goto missing
if not exist .venv\Scripts\python.exe py -3.12 -m venv .venv
if errorlevel 1 goto failed
.venv\Scripts\python.exe -m pip install -r requirements.txt
if errorlevel 1 goto failed
.venv\Scripts\python.exe -m studio setup
if errorlevel 1 goto failed
powershell.exe -NoProfile -NonInteractive -Command "$ws = New-Object -ComObject WScript.Shell; $link = Join-Path ($ws.SpecialFolders.Item('Desktop')) 'Fieldnotes.lnk'; $target = (Resolve-Path 'start.cmd').Path; $shortcut = $ws.CreateShortcut($link); if ((Test-Path -LiteralPath $link) -and $shortcut.TargetPath -ne $target) {exit 1}; $shortcut.TargetPath = $target; $shortcut.WorkingDirectory = (Get-Location).Path; $shortcut.Description = 'Open Fieldnotes video studio'; $shortcut.Save()"
if errorlevel 1 echo Desktop shortcut unavailable. Double-click start.cmd to launch Fieldnotes.
call start.cmd
exit /b %errorlevel%
:missing
echo Install Python 3.12, FFmpeg and Ollama, then reopen this file. See README.md.
:failed
pause
exit /b 1
