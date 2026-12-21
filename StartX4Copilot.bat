@echo off
setlocal
cd /d "%~dp0"

rem Launch the Steam installation only if the game is not already running.
powershell -NoProfile -Command "if (Get-Process -Name X4 -ErrorAction SilentlyContinue) { exit 0 }; exit 1"
if errorlevel 1 start "" "steam://rungameid/392160"

rem Reuse an existing Copilot bridge rather than opening a second pipe server.
powershell -NoProfile -Command "try { if ([System.IO.Directory]::GetFiles('\\.\pipe\') -like '*\x4_copilot_chat') { exit 0 } } catch {}; exit 1"
if not errorlevel 1 exit /b 0

call "%~dp0StartCopilotLive.bat"
