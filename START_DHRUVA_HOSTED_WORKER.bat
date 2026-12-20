@echo off
setlocal
set "ROOT=%~dp0"
set "PY=%ROOT%backend\.venv\Scripts\python.exe"
if not exist "%PY%" (
    echo [ERROR] Python venv not found at %PY%. Run SETUP_DHRUVA.bat first.
    pause
    exit /b 1
)
"%PY%" "%ROOT%scripts\dhruva_ops.py" start-hosted-worker %*
if errorlevel 1 pause
