@echo off
setlocal
set "ROOT=%~dp0"
set "PY=%ROOT%backend\.venv\Scripts\python.exe"
if not exist "%PY%" (
    echo [ERROR] Python venv not found at %PY%. Run SETUP_DHRUVA.bat first.
    pause
    exit /b 1
)
echo === DHRUVA AI: Offline HTML Knowledge Extraction ===
"%PY%" "%ROOT%scripts\extract_offline_faqs.py" %*
if errorlevel 1 (
    echo [ERROR] Extraction failed.
    pause
    exit /b 1
)
echo.
echo Extraction outputs written to data\sources\offline\extracted\
pause
