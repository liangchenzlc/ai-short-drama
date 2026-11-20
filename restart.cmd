@echo off
setlocal
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\project.ps1" -Action Restart %*
set "restartExit=%ERRORLEVEL%"
if /I not "%~1"=="-DryRun" pause
exit /b %restartExit%
