@echo off
setlocal
cd /d "%~dp0"
set PYTHONUTF8=1
python -B "%~dp0Source\install_local_voice.py"
if errorlevel 1 echo Local voice installation failed. Copy the error from this window.
pause
