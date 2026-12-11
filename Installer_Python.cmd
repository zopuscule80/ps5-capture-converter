@echo off
where winget >nul 2>nul
if errorlevel 1 (
    echo WinGet not found. Install Python from https://www.python.org/downloads/windows/
    echo Enable Add Python to PATH and keep Tcl/Tk.
    pause
    exit /b 1
)
echo Installing Python 3.12 via WinGet. Review the source and prompts.
winget install --id Python.Python.3.12 --exact --source winget
if errorlevel 1 echo Installation incomplete. See the messages above.
echo Close and restart Lancer.cmd after installation.
pause
