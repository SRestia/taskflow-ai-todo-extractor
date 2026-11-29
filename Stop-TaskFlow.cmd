@echo off
setlocal

cd /d "%~dp0"

echo.
echo [TaskFlow] Stopping local stack...
echo.

where docker >nul 2>nul
if errorlevel 1 (
  echo [TaskFlow] Docker was not found.
  pause
  exit /b 1
)

docker compose down
if errorlevel 1 (
  echo [TaskFlow] Failed to stop Docker Compose.
  pause
  exit /b 1
)

echo.
echo [TaskFlow] Stopped. PostgreSQL data volume was kept.
echo.
pause
