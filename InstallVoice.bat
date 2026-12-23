@echo off
setlocal
cd /d "%~dp0"
set PYTHONUTF8=1
echo Installing optional X4 Ship AI Assistant voice dependencies...
python -m pip install numpy sounddevice websocket-client langid
if errorlevel 1 (
    echo Voice installation failed. Copy the error from this window.
) else (
    python -c "import numpy, sounddevice, websocket, langid; print('Voice dependencies ready.')"
)
pause
