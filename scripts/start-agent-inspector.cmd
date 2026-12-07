@echo off
cd /d "%~dp0..\backend" || exit /b 1
echo Agent Inspector: http://127.0.0.1:8766  (Ctrl+C to stop)
".venv\Scripts\python.exe" -m scripts.agent_inspector
if errorlevel 1 pause
