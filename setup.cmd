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
call start.cmd
exit /b %errorlevel%
:missing
echo Install Python 3.12, FFmpeg and Ollama, then reopen this file. See README.md.
:failed
pause
exit /b 1
