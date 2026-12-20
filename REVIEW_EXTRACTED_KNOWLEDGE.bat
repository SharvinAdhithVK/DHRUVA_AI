@echo off
setlocal
set "ROOT=%~dp0"
set "PY=%ROOT%backend\.venv\Scripts\python.exe"
if not exist "%PY%" (
    echo [ERROR] Python venv not found at %PY%. Run SETUP_DHRUVA.bat first.
    pause
    exit /b 1
)
echo === DHRUVA AI: Review Extracted Knowledge ===
"%PY%" "%ROOT%scripts\extract_offline_faqs.py" --review %*
if errorlevel 1 pause & exit /b 1
echo.
"%PY%" "%ROOT%scripts\extract_offline_faqs.py" --capture-missing
pause
