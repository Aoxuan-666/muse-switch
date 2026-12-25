@echo off
where pythonw >nul 2>nul
if %errorlevel%==0 (
    start "" pythonw "%~dp0muse_switcher.py"
) else (
    start "" pyw "%~dp0muse_switcher.py"
)
