@echo off
setlocal
cd /d "%~dp0"
set PYTHONUTF8=1
echo X4 Ship AI Assistant - OpenAI API mode (billable requests)
echo Uses the saved Windows credential or opens a private masked input window.
python -B "%~dp0Source\copilot_bridge.py" --live %*
if errorlevel 1 pause
