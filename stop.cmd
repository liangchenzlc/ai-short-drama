@echo off
setlocal
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\project.ps1" -Action Stop %*
set "stopExit=%ERRORLEVEL%"
if /I not "%~1"=="-DryRun" pause
exit /b %stopExit%
