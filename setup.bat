@echo off
rem One-time setup for Screenplay Reader (needs internet once).
setlocal
cd /d "%~dp0"

set PY=
for %%V in (3.11 3.12 3.10) do (
    if not defined PY (
        py -%%V -c "import sys" >nul 2>&1 && set PY=py -%%V
    )
)
if not defined PY set PY=python
echo Using %PY%

if not exist .venv (
    %PY% -m venv .venv || goto :error
)
call .venv\Scripts\python -m pip install --upgrade pip || goto :error
echo Installing CPU build of PyTorch...
call .venv\Scripts\python -m pip install torch --index-url https://download.pytorch.org/whl/cpu || goto :error
echo Installing application dependencies...
call .venv\Scripts\python -m pip install -r requirements.txt || goto :error
echo Downloading offline speech models...
call .venv\Scripts\python scripts\setup_models.py || goto :error
call .venv\Scripts\python scripts\make_test_screenplay.py
echo.
echo Setup complete. Start the app with run.bat
exit /b 0

:error
echo.
echo Setup failed. See the messages above.
exit /b 1
