@echo off
setlocal
cd /d "%~dp0"
set PYTHONUTF8=1
chcp 65001 >nul
python -B "%~dp0Source\model_settings.py"
pause
