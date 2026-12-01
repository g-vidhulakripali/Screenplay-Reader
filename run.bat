@echo off
rem Start Screenplay Reader. Optionally pass a PDF path: run.bat "C:\scripts\my_script.pdf"
cd /d "%~dp0"
if not exist .venv\Scripts\pythonw.exe (
    echo The app is not installed yet. Run setup.bat first.
    pause
    exit /b 1
)
start "" .venv\Scripts\pythonw.exe run.py %*
