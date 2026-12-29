@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
 echo Run RUN_WINDOWS_BROWSER.bat first.
 pause
 exit /b 1
)
".venv\Scripts\python.exe" -m pip install -r requirements-ai.txt
if errorlevel 1 (echo AI dependency installation failed. & pause & exit /b 1)
echo Optional YOLO vehicle mode packages installed.
pause
