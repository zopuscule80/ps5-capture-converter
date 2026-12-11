@echo off
setlocal
cd /d "%~dp0"
where py.exe >nul 2>nul
if not errorlevel 1 (
    py -3 -c "import tkinter" >nul 2>nul
    if not errorlevel 1 (
        py -3 "%~dp0converter.py"
        if errorlevel 1 pause
        exit /b
    )
)
where python.exe >nul 2>nul
if not errorlevel 1 (
    python -c "import tkinter" >nul 2>nul
    if not errorlevel 1 (
        python "%~dp0converter.py"
        if errorlevel 1 pause
        exit /b
    )
)
echo Python 3 with Tkinter is required.
echo Run Installer_Python.cmd and launch again.
pause
