@echo off
setlocal
set "ROOT=%~dp0"
set "PY=%ROOT%backend\.venv\Scripts\python.exe"
if not exist "%PY%" (
    echo [ERROR] Python venv not found at %PY%. Run SETUP_DHRUVA.bat first.
    pause
    exit /b 1
)
echo === DHRUVA AI: Index Approved Offline Knowledge (Candidate Release) ===
"%PY%" "%ROOT%scripts\index_approved_knowledge.py" %*
if errorlevel 1 (
    echo [ERROR] Indexing failed.
    pause
    exit /b 1
)
echo.
echo Candidate release built (not auto-activated). Review docs\offline_faq_review.md before activation.
pause
