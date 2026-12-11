@echo off
where winget >nul 2>nul
if errorlevel 1 (
    echo WinGet not found. See https://ffmpeg.org/download.html
    echo Place ffmpeg.exe and ffprobe.exe in the bin folder.
    pause
    exit /b 1
)
echo Installing FFmpeg via WinGet. Review the source and prompts.
winget install --id Gyan.FFmpeg --exact --source winget
if errorlevel 1 echo Installation incomplete. See the messages above.
echo Close and restart the app after installation.
pause
