@echo off
setlocal
cd /d "%~dp0"
set "PY=py -3"
%PY% -c "import tkinter" >nul 2>nul
if errorlevel 1 set "PY=python"
%PY% -c "import tkinter" >nul 2>nul
if errorlevel 1 (
  echo Python with Tkinter not found. Run Installer_Python.cmd.
  pause
  exit /b 1
)
if not exist ".buildenv\Scripts\python.exe" (
  %PY% -m venv .buildenv
  if errorlevel 1 goto failed
)
".buildenv\Scripts\python.exe" -m pip install "pyinstaller>=6.11,<7"
if errorlevel 1 goto failed
if not exist "build" mkdir "build"
".buildenv\Scripts\python.exe" -m PyInstaller --noconfirm --clean --onefile --windowed --name PS5CaptureConverter --distpath "%CD%\dist" --workpath "%CD%\build" --specpath "%CD%\build" "%CD%\converter.py"
if errorlevel 1 goto failed
copy /y "dist\PS5CaptureConverter.exe" "%CD%\PS5CaptureConverter.exe" >nul
if errorlevel 1 goto failed
echo.
echo EXE created: %CD%\PS5CaptureConverter.exe
echo Keep the bin folder or install FFmpeg via WinGet.
pause
exit /b 0
:failed
echo Build failed. See the messages above.
pause
exit /b 1
