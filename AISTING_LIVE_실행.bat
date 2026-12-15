@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist ".venv-live\Scripts\python.exe" (
  echo 먼저 "AISTING_LIVE_설치.bat" 을 실행하세요.
  pause
  exit /b 1
)
set PYTHONPATH=%~dp0src
".venv-live\Scripts\python.exe" -m aisting_live %*
if errorlevel 1 pause
