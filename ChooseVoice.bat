@echo off
setlocal
cd /d "%~dp0"
set PYTHONUTF8=1
python -B "%~dp0Source\local_voice.py"
if errorlevel 1 pause
