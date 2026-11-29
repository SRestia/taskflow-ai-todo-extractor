@echo off
rem Double-click to install and start TaskFlow. The steps live in scripts\start-taskflow.ps1.
setlocal
cd /d "%~dp0"
title TaskFlow
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\start-taskflow.ps1"
set "code=%errorlevel%"
echo.
pause
exit /b %code%
