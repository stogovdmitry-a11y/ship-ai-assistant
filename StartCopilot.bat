@echo off
setlocal
cd /d "%~dp0"
set PYTHONUTF8=1
python -B "%~dp0Source\copilot_bridge.py" %*
if errorlevel 1 pause
