@echo off
setlocal
set "ROOT=%~dp0"
set "PY=%ROOT%backend\.venv\Scripts\python.exe"
if not exist "%PY%" (
    python "%ROOT%scripts\dhruva_ops.py" setup
) else (
    "%PY%" "%ROOT%scripts\dhruva_ops.py" setup
)
pause
