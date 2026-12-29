@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title HESHAM Speed Monitor - Local Browser + PLC Test
set "PYCMD="
py -3.12 -c "import sys" >nul 2>nul && set "PYCMD=py -3.12"
if not defined PYCMD (py -3.11 -c "import sys" >nul 2>nul && set "PYCMD=py -3.11")
if not defined PYCMD (py -3.14 -c "import sys" >nul 2>nul && set "PYCMD=py -3.14")
if not defined PYCMD (python -c "import sys" >nul 2>nul && set "PYCMD=python")
if not defined PYCMD (echo Python not found. Install Python 3.12 or newer. & pause & exit /b 1)
if not exist ".venv\Scripts\python.exe" (
 %PYCMD% -m venv .venv
 if errorlevel 1 (pause & exit /b 1)
)
".venv\Scripts\python.exe" -c "import flask,cv2,numpy,serial,waitress" >nul 2>nul
if errorlevel 1 (
 ".venv\Scripts\python.exe" -m pip install -r requirements.txt
 if errorlevel 1 (echo Install failed & pause & exit /b 1)
)
set "HESHAM_HOST=127.0.0.1"
set "HESHAM_PORT=5056"
set "HESHAM_AUTOSTART=0"
echo Browser: http://127.0.0.1:5056/#commission
start "HESHAM Browser Readiness Check" /min powershell -NoProfile -ExecutionPolicy Bypass -Command "$u='http://127.0.0.1:5056/api/build'; for($i=0;$i -lt 90;$i++){try{$r=Invoke-WebRequest -UseBasicParsing -Uri $u -TimeoutSec 2;if($r.StatusCode -eq 200){Start-Process 'http://127.0.0.1:5056/#commission';break}}catch{};Start-Sleep -Seconds 1}"
".venv\Scripts\python.exe" app.py
pause
