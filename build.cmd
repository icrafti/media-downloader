@echo off
setlocal
py -3.13 "%~dp0build_studio.py"
if errorlevel 1 (
  pause
  exit /b 1
)
echo Ready: "%~dp0..\MediaDownloader.next.exe"
pause
